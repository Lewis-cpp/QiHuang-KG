"""Run with .venv/bin/python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000."""

import atexit
from concurrent.futures import ThreadPoolExecutor
import logging
from pathlib import Path
import traceback
from typing import Annotated, Literal

from fastapi import FastAPI, Path as PathParam, Query
from urllib.parse import urlsplit
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from backend import ai, explain, graph, model_client, queries, schemas, services, study, vocab

app = FastAPI(title="QiHuang-KG", version="0.3.0", description="中医药知识检索与学习 · 详情、来源证据与图谱",
              responses={status: {"model": schemas.ErrorResponse} for status in (403, 404, 405, 409, 422, 500, 502, 503)})
HEALTH_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="qihuang-health")
atexit.register(HEALTH_POOL.shutdown, wait=False)


@app.exception_handler(services.ServiceError)
def service_error(request, error):
    return JSONResponse(status_code=services.ERROR_STATUS.get(error.code, 503),
                        content={"error": {"code": error.code, "message": str(error)}})


@app.exception_handler(RequestValidationError)
def invalid_query(request, error):
    return service_error(request, services.ServiceError("invalid_query", "请求参数格式、范围或长度不正确"))


@app.exception_handler(HTTPException)
def http_error(request, error):
    if error.status_code == 404:
        return service_error(request, services.ServiceError("not_found", "请求的接口不存在"))
    code = "method_not_allowed" if error.status_code == 405 else "invalid_query"
    response = service_error(request, services.ServiceError(code, "请求方法或参数不正确"))
    response.headers.update(error.headers or {})
    return response


@app.middleware("http")
async def unexpected_errors(request, call_next):
    # Browser requests for model-backed endpoints and study write endpoints must originate from this local UI.
    is_ai_write = request.method == "POST" and request.url.path.startswith("/api/v1/ai/")
    is_study_write = request.method in ("POST", "PUT", "DELETE") and request.url.path.startswith("/api/v1/study/")
    if is_ai_write or is_study_write:
        origin = request.headers.get("origin")
        allowed = {"localhost", "127.0.0.1", "::1", "testserver"}
        try:
            local = request.url.hostname in allowed
            same_origin = not origin or (urlsplit(origin).scheme == request.url.scheme
                                         and urlsplit(origin).netloc == request.headers.get("host"))
        except ValueError:
            local = same_origin = False
        if not local or not same_origin or request.headers.get("sec-fetch-site") == "cross-site":
            return service_error(request, services.ServiceError("origin_denied", "请从本机项目页面发起请求"))
    try:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response
    except Exception as error:
        # Never format str(error) (may contain DSNs/secrets); attach path and frames on LogRecord extra.
        logging.getLogger(__name__).error(
            "Unhandled API exception: %s", type(error).__name__,
            extra={"method": request.method, "path": request.url.path,
                   "stack": "".join(traceback.format_tb(error.__traceback__))},
        )
        return service_error(request, services.ServiceError("internal_error", "服务暂时无法处理请求"))


ENTITY_PATTERN = vocab.ENTITY_PATTERN  # one definition guards path parameters and AI request bodies alike
EntityID = Annotated[str, PathParam(pattern=ENTITY_PATTERN, description="来源:实体类型:键")]
EvidenceID = Annotated[str, PathParam(pattern=vocab.EVIDENCE_ID_PATTERN, description="证据的稳定 ID")]
NoteID = Annotated[str, PathParam(pattern=vocab.NOTE_ID_PATTERN, description="学习笔记的 UUID")]
BuildID = Annotated[str | None, Query(pattern=vocab.BUILD_ID_PATTERN, description="可选发布批次，不一致时返回 409")]
RequiredBuildID = Annotated[str, Query(pattern=vocab.BUILD_ID_PATTERN, description="当前发布批次，不一致时返回 409")]
Limit = Annotated[int, Query(ge=1, le=50, description="每页条数")]
PageNum = Annotated[int, Query(ge=1, le=10000, description="页码，从 1 开始")]
SearchOffset = Annotated[int, Query(ge=0, le=50000, description="检索目录起始位置")]
Offset = Annotated[int, Query(ge=0, le=10000, description="跳过的条数")]


@app.get("/api/v1/health/live", response_model=schemas.LiveStatus, summary="进程存活探针")
def live():
    return {"status": "alive"}


def checked(fn):
    try:
        return fn()
    except services.ServiceError as error:
        return dict(status="unavailable", code=error.code, message=str(error))
    except Exception:
        return dict(status="unavailable", code="internal_error", message="健康检查异常")


@app.get("/api/v1/health", response_model=schemas.Health,
         responses={503: {"model": schemas.Health}}, summary="数据库、图谱与模型健康状态")
def health():
    pg = HEALTH_POOL.submit(checked, services.database_health)
    neo4j = HEALTH_POOL.submit(checked, services.graph_health)
    components = dict(database=pg.result(), neo4j=neo4j.result(), model=model_client.status())
    components["neo4j"].setdefault("projection", "not_ready")
    ready = components["database"]["status"] == "ready"
    projection = components["neo4j"]
    build = components["database"].get("build_id")
    projection["queryable"] = bool(ready and build and projection["status"] == "ready"
                                   and projection["projection"] == "full" and projection.get("build_id") == build)
    all_verified = projection["queryable"] and components["model"]["status"] == "verified"
    return JSONResponse(status_code=200 if ready else 503, content=dict(
        status="ready" if all_verified else "degraded" if ready else "unavailable", services=components))


@app.get("/api/v1/stats", response_model=schemas.Stats, summary="当前发布批次规模统计")
def stats(build_id: BuildID = None):
    return services.stats(build_id)


@app.get("/api/v1/entities", response_model=schemas.EntityPage, summary="实体检索与类型目录")
def entities(q: Annotated[str, Query(max_length=100, description="按名称、别名、拼音或药性译名查询，留空浏览目录")] = "",
             type: Annotated[str | None, Query(description="实体类型")] = None,
             dataset: Annotated[Literal[vocab.DATASETS] | None, Query(description="来源数据集")] = None,
             limit: Limit = 20, offset: SearchOffset = 0, build_id: BuildID = None):
    if type is not None and type not in vocab.TYPES:
        raise services.ServiceError("invalid_type", "不支持的实体类型")
    return queries.search_entities(q, type, dataset, limit, offset, build_id)


@app.get("/api/v1/graph/sample", response_model=schemas.SampleGraph, summary="四君子汤引导样例图")
def sample_graph(build_id: BuildID = None):
    return services.sample_graph(build_id)


@app.get("/api/v1/graph", response_model=schemas.GraphPage, summary="图数据库中的一跳邻域")
def graph_neighborhood(center: Annotated[str, Query(pattern=ENTITY_PATTERN, description="中心实体 ID")],
                       relation: Annotated[list[Literal[vocab.RELATIONS]] | None,
                                           Query(description="关系类型，可重复；为空时不过滤")] = None,
                       build_id: BuildID = None):
    return graph.neighborhood(center, sorted(set(relation)) if relation else None, build_id)


@app.get("/api/v1/graph/paths", response_model=schemas.RelationPage, summary="图数据库中的两跳路径")
def graph_paths(template: Annotated[Literal[tuple(graph.PATH_TEMPLATES)], Query(description="路径模板")],
                entity_id: Annotated[str, Query(pattern=ENTITY_PATTERN, description="起点实体 ID")],
                limit: Limit = 20, offset: Offset = 0, build_id: BuildID = None):
    return graph.paths(template, entity_id, limit, offset, build_id)


@app.get("/api/v1/entities/{id}", response_model=schemas.EntityDetail, summary="实体详情")
def entity_detail(id: EntityID, build_id: BuildID = None):
    return queries.entity_detail(id, build_id)


@app.get("/api/v1/entities/{id}/explanation-materials", response_model=schemas.AIExplainResult,
         summary="不调用模型，直接查阅方剂解释的原始材料")
def explanation_materials(id: EntityID, build_id: BuildID = None):
    return explain.materials_only(id, build_id)


@app.get("/api/v1/entities/{id}/evidence", response_model=schemas.EvidencePage, summary="实体证据分页")
def entity_evidence(id: EntityID, limit: Limit = 20, offset: Offset = 0, build_id: BuildID = None):
    return queries.entity_evidence(id, limit, offset, build_id)


@app.get("/api/v1/evidence/{id}", response_model=schemas.EvidenceDetail, summary="证据详情与原始字段值")
def evidence_detail(id: EvidenceID, build_id: BuildID = None):
    return queries.evidence_detail(id, build_id)


@app.get("/api/v1/entities/{id}/relations", response_model=schemas.NeighborPage, summary="按关系类型和方向分页列出邻居")
def entity_relations(id: EntityID, relation: Annotated[Literal[vocab.RELATIONS], Query(description="关系类型")],
                     direction: Annotated[Literal['out', 'in'], Query(description="out 为出边，in 为入边")],
                     limit: Limit = 20, offset: Offset = 0, build_id: BuildID = None):
    return queries.entity_relations(id, relation, direction, limit, offset, build_id)


@app.get("/api/v1/entities/{id}/formula-notes", response_model=schemas.FormulaNotes,
         summary="方剂关联证候的症状与组成药物的注意事项（来源原文）")
def formula_notes(id: EntityID, build_id: BuildID = None):
    return queries.formula_notes(id, build_id)


@app.get("/api/v1/datasets", response_model=schemas.DatasetPage, summary="来源、版本、许可与署名")
def datasets(build_id: BuildID = None):
    return queries.datasets(build_id)


@app.get("/api/v1/relation-queries", response_model=schemas.RelationPage, summary="固定模板的关系查询")
def relation_query(template: Annotated[Literal[tuple(vocab.QUERY_TEMPLATES)], Query(description="查询模板")],
                   entity_id: Annotated[str, Query(pattern=ENTITY_PATTERN, description="起点实体 ID")],
                   limit: Limit = 20, offset: Offset = 0, build_id: BuildID = None):
    return queries.relation_query(template, entity_id, limit, offset, build_id)


@app.post("/api/v1/ai/query", response_model=schemas.AIQueryResult,
          summary="自然语言条件查询：模型只提出白名单条件，后端校验、解析后执行参数化查询")
def ai_query(body: schemas.AIQueryRequest):
    if body.question is not None:
        return ai.ask(body.question, body.build_id)
    # Disambiguated conditions skip the model: a second call could propose different conditions (M4 doc §8).
    conditions = [item.model_dump() for item in body.conditions]
    return dict(ai.answer(body.target_type, conditions, build_id=body.build_id), model=None, prompt_version=None)


@app.post("/api/v1/ai/explain", response_model=schemas.AIExplainResult,
          summary="带引用的方剂解释：模型只依据后端材料生成，逐句校验通过后返回")
def ai_explain(body: schemas.AIExplainRequest):
    return explain.explain(body.entity_id, body.build_id)


@app.get("/api/v1/study/notes", response_model=schemas.StudyNotesPage, summary="分页查询学习笔记与标签统计")
def study_notes(
    entity_id: Annotated[str | None, Query(pattern=ENTITY_PATTERN, description="按主实体 ID 筛选")] = None,
    tag: Annotated[Literal[vocab.STUDY_TAGS] | None, Query(description="按学习标签筛选")] = None,
    q: Annotated[str, Query(max_length=100, description="按标题或正文关键字子串筛选")] = "",
    page: PageNum = 1,
    page_size: Limit = 20,
    build_id: BuildID = None,
):
    return study.list_notes(entity_id, tag, q, page, page_size, build_id)


@app.post("/api/v1/study/notes", status_code=201, response_model=schemas.StudySaveResult,
          summary="新建学习笔记并尝试同步到知识图谱")
def create_study_note(body: schemas.StudyNoteCreate):
    return study.create_note(
        build_id=body.build_id,
        entity_id=body.entity_id,
        related_entity_id=body.related_entity_id,
        title=body.title,
        tag=body.tag,
        content=body.content,
    )


@app.put("/api/v1/study/notes/{note_id}", response_model=schemas.StudySaveResult,
         summary="按乐观锁版本更新学习笔记并尝试同步到知识图谱")
def update_study_note(note_id: NoteID, body: schemas.StudyNoteUpdate):
    return study.update_note(
        note_id,
        build_id=body.build_id,
        entity_id=body.entity_id,
        related_entity_id=body.related_entity_id,
        title=body.title,
        tag=body.tag,
        content=body.content,
        version=body.version,
    )


@app.delete("/api/v1/study/notes/{note_id}", response_model=schemas.StudyDeleteResult,
            summary="按乐观锁版本删除学习笔记并记录删除审计")
def delete_study_note(
    note_id: NoteID,
    version: Annotated[int, Query(ge=1, description="笔记当前乐观锁版本号")],
    build_id: RequiredBuildID,
):
    return study.delete_note(note_id, version, build_id)


@app.get("/api/v1/study/audit", response_model=schemas.StudyAuditPage, summary="查询学习笔记审计记录")
def study_audit(
    note_id: Annotated[str | None, Query(pattern=vocab.NOTE_ID_PATTERN, description="可选笔记 UUID，仅看该笔记审计")] = None,
    limit: Limit = 20,
    build_id: BuildID = None,
):
    return study.list_audit(note_id, limit, build_id)


@app.get("/api/v1/study/related", response_model=schemas.StudyRelatedPage,
         summary="通过 Neo4j 一跳关系发现相邻实体的学习笔记")
def study_related(
    entity_id: Annotated[str, Query(pattern=ENTITY_PATTERN, description="当前实体 ID")],
    limit: Limit = 20,
    build_id: BuildID = None,
):
    return study.related_notes(entity_id, limit, build_id)


# --- 生产托管（m7-spec §1）：构建产物存在时，同一进程提供页面与接口；否则与开发模式完全一致。 ---
DIST = (Path(__file__).resolve().parents[1] / "frontend" / "dist").resolve()

if (DIST / "index.html").is_file():
    from fastapi.responses import FileResponse
    from starlette.staticfiles import StaticFiles

    if (DIST / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa_fallback(path: str):
        if path == "api" or path.startswith("api/"):
            raise services.ServiceError("not_found", "请求的接口不存在")
        # Only files inside dist are ever served; the request path is never mapped onto the repository.
        candidate = (DIST / path).resolve()
        if path and candidate.is_file() and candidate.is_relative_to(DIST):
            return FileResponse(candidate)
        return FileResponse(DIST / "index.html", media_type="text/html",
                            headers={"Cache-Control": "no-cache"})
