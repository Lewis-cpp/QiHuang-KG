# QiHuang-KG

面向中医药学习者的知识图谱检索与学习系统，提供名称与别名检索、实体详情、来源证据、关系图谱、AI 条件查询和带引用的方剂解释。AI 解释会校验引用、药物角色与剂量；校验失败时降级展示原始材料。

业务数据保存在 PostgreSQL 或 Vastbase，Neo4j 提供图谱查询，Vue 前端由 FastAPI 托管。
数据包含 20,374 个实体、179,502 条关系和 291,308 条证据。
已在 Vastbase G100 V3.0 Build 9（PG 模式、UTF-8）实机完成全量导入，6 张数据表的行数和内容摘要、两个业务视图的统计及排序后前 100 行均与 PostgreSQL 一致。新安装默认使用 PostgreSQL，运行时以 `config/app.json` 为准。

`main` 保留可运行应用、核心数据、配置示例、评测集、自动化测试与架构治理套件。完整开发设计文档、里程碑验收报告、截图及评测记录保留在 `feat/m7-delivery` 归档分支。

## 环境要求

- Python 3.12
- Node.js 24（含 npm）
- Docker 与 Docker Compose v2

以下命令在仓库根目录执行。服务默认只监听本机，数据库数据保存在 Docker 命名卷中。

## 首次安装

```sh
git clone https://github.com/Lewis-cpp/QiHuang-KG.git
cd QiHuang-KG
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
python3.12 scripts/setup_services.py
docker compose up -d --wait
.venv/bin/python scripts/prepare_data.py
```

最后一步输出 `release` 路径和 `build_id`。将下面的 `BUILD_ID` 替换为该值，再继续：

```sh
.venv/bin/python scripts/import_vastbase.py --engine postgresql --release var/prepared/BUILD_ID
python3.12 scripts/setup_services.py
.venv/bin/python scripts/setup_reader.py --engine postgresql --dry-run
.venv/bin/python scripts/setup_reader.py --engine postgresql --dedicated
.venv/bin/python scripts/project_graph.py
```

导入成功时状态为 `imported`（重复导入为 `reused`）。
第二次运行 `setup_services.py` 根据导入报告生成应用配置。`setup_reader.py` 先用 `--dry-run` 预览授权计划。上面的 `--dedicated` 仅适用于项目独占的数据库，必要时会撤回 PUBLIC 建临时表或在 public 中建表的权限。共享库请交由管理员单独授权。已有同名角色默认拒绝接管。旧版专用账号需要确认归属，并用原有连接凭据加 `--adopt-existing` 迁移一次。脚本不重设已有密码或删除成员关系。

检索支持按来源或类型浏览、正名和别名、药性中文译名、常用繁体字及资料中有记录的完整拼音。拼音可省略空格和声调。中文药性对照见 `backend/medicinalProperties.json`，繁简转换使用 Windows zh-CN 字符映射的静态快照，不处理依赖语境的多义字。未配置模型时可以直接填写配伍条件，或在方剂详情中查阅原始材料。模型调用日志不保留问题与生成内容。

发布前请独立核对新批次与抽样证据，再更新 `tests/fixtures/release.json` 和示例配置。不要自动按运行中的接口返回值刷新预期批次。源码和评测集使用 LF，原始数据保留来源字节。
图谱首次投影状态为 `projected`，重复执行为 `reused`。

## 构建与启动

```sh
npm --prefix frontend ci
npm --prefix frontend run build
.venv/bin/python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
```

打开 [项目首页](http://127.0.0.1:8000/)，
[接口文档](http://127.0.0.1:8000/docs)提供全部接口说明。
[健康检查](http://127.0.0.1:8000/api/v1/health)分别返回关系库、图谱和模型状态；
模型未配置时整体为 `degraded`，普通检索与图谱仍可使用。

已有环境再次启动，只需执行 `docker compose up -d --wait`，然后启动后端。前端源码变更后重新构建。

开发时可在另一终端运行以下命令，使用 [前端开发页面](http://127.0.0.1:5174/)；后端仍在 8000 端口运行：

```sh
npm --prefix frontend run dev
```

## 测试与架构校验

仓库包含不修改数据库、不触发真实模型计费调用的零副作用测试与治理门禁，覆盖前端构建与契约测试、数据流水线校验、后端接口与治理测试、部署测试及跨层架构门禁（`EA-01`–`EA-07`）：

```sh
env -u PYTHONPATH -u all_proxy -u ALL_PROXY .venv/bin/python tests/run_unit.py
```

日常迭代可跳过耗时约 1 分钟的 199k 记录全量流水线重建测试：

```sh
env -u PYTHONPATH -u all_proxy -u ALL_PROXY .venv/bin/python tests/run_unit.py --skip-pipeline
```

单独运行前端类型检查、构建与契约测试（含 TypeScript/OpenAPI 契约、AST 安全与分层护栏、`style.css` 样式卫生检查）：

```sh
npm --prefix frontend run build
npm --prefix frontend test
```

## 配置 AI 模型

自然语言检索和循证释义需要模型。关键词、图谱、配伍条件、同名消歧和查看原始材料均在本地执行。健康检查读取最近验证结果，不会产生模型费用。

### Windows 本机使用 DeepSeek

在项目根目录运行以下命令，使用已安装项目依赖的 Python。配置工具在交互窗口中隐藏输入。更换密钥时，在第一条命令末尾添加 `--replace`。

```powershell
python scripts/configure_deepseek.py
python scripts/verify_environment.py --check-model
```

工具使用当前 Windows 账户的 DPAPI 加密凭据，保存在 `%LOCALAPPDATA%\QiHuang-KG\credentials`。移动到另一台电脑或切换账户后需要重新配置。项目的 `config/model.json` 只记录模型、凭据存储方式及调用参数。默认使用 `deepseek-flash` 和官方域名，调用时发送 `max_tokens` 并关闭思考模式。重新配置后请完成真实验证再使用。输入的问题或用于释义的材料会发往模型服务，避免输入个人信息。退出页面可能无法撤回已发送的计费请求。

本地部署仅监听回环地址。浏览器中使用同源页面调用 AI 接口。此模式没有多用户登录与个人计费额度，不适合直接发布到公网。

### 其他兼容模型

使用支持聊天补全、`response_format=json_object` 和 `max_completion_tokens` 的兼容模型服务。

```sh
cp config/model.example.json config/model.json
chmod 600 config/model.json
```

在 `config/model.json` 中填写服务的 `base_url` 和准确的 `model` 名称。`base_url` 不包含 `/chat/completions`。示例使用环境变量提供密钥：

```sh
export QIHUANG_MODEL_API_KEY='替换为你的模型密钥'
env -u all_proxy -u ALL_PROXY .venv/bin/python scripts/verify_environment.py --check-model
```

验证最多产生两次计费调用，通过后模型状态为 `verified`。
验证和后端启动需要使用同一密钥环境变量；修改环境变量后重启后端。
也可在私有 `model.json` 中填写 `api_key`，同名环境变量优先。

模型调用默认超时 30 秒。解释生成可能需要约 20 秒；服务不可用或内容未通过校验时，页面显示原因及原始材料。

## 配置与数据维护

| 文件或目录 | 用途 |
| --- | --- |
| `backend/`、`backend/prompts/` | 领域词表（`vocab.py`）、业务接口、模型调用、内容校验与运行时提示词 |
| `frontend/` | Vue 3 前端源码（v0.3 界面与设计令牌）、`tests/` 前端单测与契约测试、`dist/` 构建产物 |
| `scripts/` | 数据准备、导入、只读账号、图谱投影、环境验证及建表 SQL |
| `tests/` | 单元测试、部署测试、架构与治理门禁测试及统一运行入口（`run_unit.py`） |
| `eval/` | AI 冻结评测集（`dev.jsonl`、`test.jsonl` 及 SHA-256 校验文件） |
| `datasets/raw/`、`datasets/curated/` | 两个实际使用的数据源、来源记录和更正依据 |
| `config/*.example.json` | 应用、模型与 Vastbase 配置示例 |
| `config/app.json` | 当前数据库类型、schema 与 `build_id`，由初始化脚本生成 |
| `config/postgresql*.json` | PostgreSQL 导入账号与应用只读账号 |
| `config/neo4j.json`、`config/neo4j.env` | Neo4j 连接与容器认证 |
| `var/` | 私有凭据、数据批次、模型验证及运行报告 |

私有配置、密钥、构建产物与运行数据均被 Git 忽略。可通过环境变量 `QIHUANG_CONFIG_DIR` 覆盖默认 `config/` 配置目录。初始化脚本复用已有数据库凭据；数据库初始化后，不要仅修改配置文件中的密码。

默认连接地址：PostgreSQL 为 `127.0.0.1:15432`（数据库 `qihuang`），
Neo4j Bolt 为 `127.0.0.1:17687`，
[Neo4j Browser](http://127.0.0.1:17474/)可检查图数据库。

数据准备脚本对原始输入、转换代码与 SQL 计算指纹，生成可重复校验的批次。
更新转换代码后，重新准备数据可能得到新的 `build_id`。
切换已有环境的批次前备份 `config/app.json`；新批次导入成功后，再更新其中的 `schema` 和 `build_id`，
运行 `setup_reader.py`、`project_graph.py` 并重启后端。保留旧 schema 与图谱批次，便于回滚。

### 备份与恢复

保留 `datasets/`、已准备的 `var/prepared/` 批次目录以及私有配置。
关系库可用同一批次重新导入，随后恢复应用配置并重建只读账号授权。
Neo4j 可通过 `project_graph.py` 从当前关系库重新构建；已有完整投影需要重写时使用 `--rebuild`。新图谱按独立编号分批写入，核对节点内容、关系端点、属性及证据后，在同一事务中发布完整图与样例图指针。历史图谱只在确认不再用于回退时清理，`--prune` 会拒绝当前批次和仍被引用的物理图谱。

`docker compose down` 保留数据库卷；`docker compose down -v` 会删除数据库数据。恢复后检查两库批次一致及健康状态。

### 使用 Vastbase

复制 `config/vastbase.example.json` 与 `config/vastbase_reader.example.json`
为去掉 `.example` 的私有文件，填写真实连接信息。
Vastbase 所需驱动（`requirements-vastbase.txt`）已固定哈希在 `requirements.lock` 中，无需在 `pip install -r requirements.lock` 时重复传入。
先运行连接与兼容性检查（含锁超时与字段长度校验），再导入同一准备批次：

```sh
.venv/bin/python scripts/import_vastbase.py --engine vastbase
.venv/bin/python scripts/import_vastbase.py --engine vastbase --release var/prepared/BUILD_ID
```

仅导入和校验时只需 `config/vastbase.json`，无需切换应用。导入报告默认保存在 `var/vastbase-report.json`。
G100 可能通过 `version()` 返回 PostgreSQL 兼容版本，脚本会检查 `pg_catalog.vb_version()`。若实例限制设置锁超时，脚本使用 2 秒语句超时限制视图替换。

切换应用前，先用导入报告中的 schema 运行 `scripts/setup_reader.py --engine vastbase --schema SCHEMA --dry-run` 检查授权计划。共享实例没有建角色权限时，请管理员配置独立只读账号。确认授权后再将 `config/app.json` 的 `database_engine` 改为 `vastbase`，填入报告中的 `schema` 和 `build_id`，核对 Neo4j 投影批次并重启后端。

本次课程环境使用组账号连接 Vastbase。应用强制开启只读事务并检查 `transaction_read_only`，写操作实测返回 `25006`。组账号本身仍有写权限，独立只读角色测试要求的 `42501` 尚未满足。学校实例不支持 TLS，请勿将服务对外开放或传输私密数据。

本机保留了同批次的 PostgreSQL 回退配置。可以另开进程核验回退服务，无需修改正在运行的主服务。

```sh
QIHUANG_CONFIG_DIR="$PWD/var/postgres-fallback" .venv/bin/python -m uvicorn backend.app:app --host 127.0.0.1 --port 8001
```

`var/postgres-fallback` 为本机私有目录，不随仓库分发。需要永久回退时，确认两库批次一致后，用该目录的 `app.json` 替换 `config/app.json` 并重启。

## 常见问题

| 现象 | 处理 |
| --- | --- |
| 图数据库不可用或投影未完成 | 启动 Neo4j 后重新运行 `scripts/project_graph.py` |
| AI 显示模型未就绪 | 检查私有配置、密钥与模型名称，重新执行 `--check-model` 验证 |
| 409 `snapshot_changed` | 页面点击“刷新”，清除保存的旧批次 |
| 503 `build_mismatch` | 核对应用配置与关系库、图谱的 `build_id`，完成授权和投影 |
| 模型返回 401 或 429 | 检查密钥、配额与服务限流 |
| 提示代理配置无效 | 在验证和后端启动命令前加 `env -u all_proxy -u ALL_PROXY` |

## 数据来源与许可

- 本草典开放数据：Bencaodian Editorial / 本草典编辑部，CC BY-SA 4.0。
  来源声明保留在 `datasets/raw/bencaodian/_source-page.md`，
  署名信息在 `datasets/curated/bencaodian.json`。
- TCM-MKG V1.0：Zeng, Jingqi；Jia, Xiaobin，CC BY-NC 4.0。
  原始元数据保留在 `datasets/raw/tcm-mkg/_record.json`，
  数据标识为 DOI `10.5281/zenodo.13763953`。

保留两源数据各自的署名与许可约束。系统用于资料检索与学习，数据及 AI 解释不构成诊疗建议。

### 浏览器回归

在本机已启动课设服务、安装 Edge 且 Node.js 能加载 Playwright 的环境运行 `node tests/browser_regression.cjs 8000`。该脚本检查来源浏览、拼音与繁简、未配置模型时的交互、本地配伍查询、详情返回位置、慢速筛选下的路径叠加、证据折叠和手机宽度。模型错误由测试模拟。截图保存在忽略目录 `var/browser-tests/`。

## 学习笔记与知识标注（M8）

M8 在独立模式 `qihuang_study` 中提供共享学习笔记工作区（`/notes` 与 `/api/v1/study/*`），核心只读库和发布批次 `build_id` 保持不变。通过 `sp_save_study_note` 存储过程与 `trg_study_note_touch` / `trg_study_note_audit` 触发器维护乐观锁版本与追加式审计，并将笔记副本同步至 Neo4j 实现一跳关联笔记发现。

复制 `config/postgresql_study.example.json` 或 `config/vastbase_study.example.json` 为去掉 `.example` 的私有配置后，按引擎初始化学习模式并核对学习子图：

```sh
.venv/bin/python scripts/setup_study.py --engine vastbase --dry-run
.venv/bin/python scripts/setup_study.py --engine vastbase
.venv/bin/python scripts/sync_study_graph.py
.venv/bin/python scripts/sync_study_graph.py --apply
```
