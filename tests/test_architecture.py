"""Machine-enforceable architecture and cross-layer contract gates (EA-01..EA-05, EA-07).

Runs completely offline without PostgreSQL, Neo4j, or billed LLM calls:
    env -u PYTHONPATH -u all_proxy -u ALL_PROXY .venv/bin/python -m unittest -v tests.test_architecture
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from backend import ai, app as app_module, explain, graph, model_client, queries, schemas, services, vocab
import import_core
import prepare_data

BACKEND_DIR = ROOT / "backend"
SCRIPTS_DIR = ROOT / "scripts"
FRONTEND_SRC = ROOT / "frontend" / "src"

# Strictly acyclic backend module dependency allowlist (module -> allowed `backend.*` imports).
BACKEND_ALLOWED_IMPORTS: dict[str, set[str]] = {
    "__init__": set(),
    "vocab": set(),
    "schemas": {"vocab"},
    "services": {"vocab"},
    "model_client": {"vocab", "services"},
    "queries": {"vocab", "services"},
    "graph": {"vocab", "services", "queries"},
    "ai": {"vocab", "services", "queries", "model_client"},
    "explain": {"vocab", "services", "queries", "model_client"},
    "study": {"vocab", "services", "queries", "graph"},
    "app": {"vocab", "schemas", "services", "model_client", "queries", "graph", "ai", "explain", "study"},
}

# Third-party top-level packages allowed per backend module (`vocab` must stay pure stdlib).
BACKEND_ALLOWED_THIRD_PARTY: dict[str, set[str]] = {
    "__init__": set(),
    "vocab": set(),
    "schemas": {"pydantic"},
    "services": {"psycopg2", "neo4j"},
    "model_client": {"httpx", "private_files"},
    "queries": set(),
    "graph": set(),
    "ai": {"pydantic"},
    "explain": {"pydantic"},
    "study": set(),
    "app": {"fastapi", "starlette"},
}

# Scripts that MUST remain 100% Python stdlib (plus sibling stdlib scripts) for host bootstrap / reproducibility.
STDLIB_ONLY_SCRIPTS: dict[str, set[str]] = {
    "import_core.py": set(),
    "prepare_data.py": {"import_core"},
    "setup_postgres.py": {"private_files"},
    "setup_services.py": {"setup_postgres"},
}

# Frozen two-stage content-addressed release digests on `main` (22 hashed input files total).
RELEASE = json.loads((ROOT / "tests/fixtures/release.json").read_text(encoding="utf-8"))
EXPECTED_CORE_BUILD_ID = RELEASE["core_build_id"]
EXPECTED_MAIN_BUILD_ID = RELEASE["build_id"]
EXPECTED_FROZEN_EVAL_SHA256 = "84f848dac94c6bed765a578f22b7e7ee62fbf27a4e38e7ad1d6f8b807384f33f"

# Dynamic `f"{name}_not_configured"` config names loaded via `services.config(name)`.
DYNAMIC_CONFIG_ERRORS = {
    "app_not_configured",
    "postgresql_not_configured",
    "postgresql_reader_not_configured",
    "postgresql_study_not_configured",
    "vastbase_not_configured",
    "vastbase_reader_not_configured",
    "vastbase_study_not_configured",
    "neo4j_not_configured",
    "model_not_configured",
}

FORBIDDEN_SQL_PATTERNS = (
    (re.compile(r"::\s*jsonb\b", re.I), "::jsonb cast"),
    (re.compile(r"\bjsonb_[a-z0-9_]+\b", re.I), "jsonb_* function"),
    (re.compile(r"\bILIKE\b", re.I), "ILIKE operator"),
    (re.compile(r"\bpg_trgm\b", re.I), "pg_trgm extension"),
    (re.compile(r"\bDISTINCT\s+ON\s*\(", re.I), "DISTINCT ON"),
    (re.compile(r"\bFILTER\s*\(\s*WHERE\b", re.I), "FILTER (WHERE ...)"),
    (re.compile(r"\bRETURNING\b", re.I), "RETURNING clause"),
    (re.compile(r"\bON\s+CONFLICT\b", re.I), "ON CONFLICT clause"),
)

# Only `%(param)s::text` in `backend/queries.py` is registered in the M6 Vastbase compatibility table.
ALLOWED_TYPECAST_RE = re.compile(r"%\([a-z_]+\)s::text\b")


def parse_py(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def collect_imports(tree: ast.AST) -> tuple[set[str], set[str]]:
    """Return (top_level_modules, backend_submodules) imported anywhere in `tree`."""
    top_level: set[str] = set()
    backend_mods: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                top_level.add(parts[0])
                if parts[0] == "backend" and len(parts) > 1:
                    backend_mods.add(parts[1])
        elif isinstance(node, ast.ImportFrom):
            if node.level and node.level > 0:
                if node.module:
                    backend_mods.add(node.module.split(".")[0])
                else:
                    for alias in node.names:
                        backend_mods.add(alias.name.split(".")[0])
            elif node.module:
                parts = node.module.split(".")
                top_level.add(parts[0])
                if parts[0] == "backend":
                    if len(parts) > 1:
                        backend_mods.add(parts[1])
                    else:
                        for alias in node.names:
                            backend_mods.add(alias.name.split(".")[0])
    return top_level, backend_mods


def sql_check_values(ddl: str, column: str) -> set[str]:
    pattern = re.compile(rf"\b{re.escape(column)}\b[^,;]*?\bCHECK\s*\(\s*{re.escape(column)}\s+IN\s*\(([^)]+)\)\s*\)", re.S)
    match = pattern.search(ddl)
    if not match:
        raise AssertionError(f"Could not find CHECK ({column} IN (...)) in DDL")
    return set(re.findall(r"'([^']+)'", match.group(1)))


def parse_endpoint_triples_from_sql(sql_text: str) -> set[tuple[str, str, str]]:
    triples: set[tuple[str, str, str]] = set()
    pattern = re.compile(
        r"\(e\.relation='([^']+)'\s+AND\s+"
        r"(?:s\.type='([^']+)'|s\.type\s+IN\s*\(([^)]+)\))\s+AND\s+"
        r"t\.type='([^']+)'\)"
    )
    for relation, src_one, src_many, target in pattern.findall(sql_text):
        sources = [src_one] if src_one else re.findall(r"'([^']+)'", src_many)
        for src in sources:
            triples.add((relation, src, target))
    return triples


def normalize_endpoint_rules(rules: object) -> set[tuple[str, str, str]]:
    triples: set[tuple[str, str, str]] = set()
    if isinstance(rules, dict):
        for rel, spec in rules.items():
            sources, targets = spec
            src_iter = (sources,) if isinstance(sources, str) else sources
            dst_iter = (targets,) if isinstance(targets, str) else targets
            for s in src_iter:
                for t in dst_iter:
                    triples.add((rel, s, t))
    else:
        for item in rules:  # type: ignore[union-attr]
            rel, src, dst = item
            src_iter = (src,) if isinstance(src, str) else src
            dst_iter = (dst,) if isinstance(dst, str) else dst
            for s in src_iter:
                for t in dst_iter:
                    triples.add((rel, s, t))
    return triples


def ts_object_keys(path: Path, export_name: str) -> set[str]:
    text = path.read_text(encoding="utf-8")
    match = re.search(rf"export\s+const\s+{re.escape(export_name)}(?:\s*:[^=]+)?\s*=\s*\{{", text)
    if not match:
        raise AssertionError(f"export const {export_name} = {{...}} not found in {path.name}")
    i, depth = match.end() - 1, 0
    end = len(text)
    for idx in range(i, len(text)):
        if text[idx] == "{":
            depth += 1
        elif text[idx] == "}":
            depth -= 1
            if depth == 0:
                end = idx
                break
    block = text[i + 1 : end]
    # Extract top-level property keys only (depth 0 relative to `block`).
    keys: set[str] = set()
    sub_depth = 0
    token_buf: list[str] = []
    for ch in block:
        if ch in "{[(":
            if sub_depth == 0:
                segment = "".join(token_buf)
                for m in re.finditer(r"(?:^|[,;\n])\s*(?:'([^']+)'|\"([^\"]+)\"|([A-Za-z_][A-Za-z0-9_]*))\s*:", segment + ":"):
                    pass
            sub_depth += 1
        elif ch in "}])":
            sub_depth -= 1
        elif sub_depth == 0:
            token_buf.append(ch)
    flat = "".join(token_buf)
    for m in re.finditer(r"(?:^|[,;\n])\s*(?:'([^']+)'|\"([^\"]+)\"|([A-Za-z_][A-Za-z0-9_]*))\s*:", flat):
        key = m.group(1) or m.group(2) or m.group(3)
        if key:
            keys.add(key)
    return keys


class ArchitectureGateTests(unittest.TestCase):
    """EA-01..EA-05 & EA-07 automated architectural invariants."""

    # ------------------------------------------------------------------
    # EA-01: Layering, Acyclic Imports, and Stdlib Purity
    # ------------------------------------------------------------------
    def test_ea01_backend_layering_and_acyclic_dependencies(self):
        stdlib = sys.stdlib_module_names
        graph_edges: dict[str, set[str]] = {}

        for path in sorted(BACKEND_DIR.glob("*.py")):
            mod = path.stem
            self.assertIn(mod, BACKEND_ALLOWED_IMPORTS, f"Unregistered backend module {path.name}; update architecture map")
            tree = parse_py(path)
            top_level, backend_mods = collect_imports(tree)
            backend_mods.discard(mod)
            graph_edges[mod] = backend_mods

            self.assertNotIn("scripts", top_level, f"{path.name} must never import scripts.*")
            script_STEMS = {p.stem for p in SCRIPTS_DIR.glob("*.py")}
            self.assertFalse(top_level & script_STEMS, f"{path.name} imported a script module directly: {top_level & script_STEMS}")

            disallowed_internal = backend_mods - BACKEND_ALLOWED_IMPORTS[mod]
            self.assertEqual(
                disallowed_internal,
                set(),
                f"EA-01 layering violation in backend/{path.name}: forbidden backend imports {sorted(disallowed_internal)}",
            )

            third_party = top_level - stdlib - {"backend"}
            disallowed_tp = third_party - BACKEND_ALLOWED_THIRD_PARTY[mod]
            self.assertEqual(
                disallowed_tp,
                set(),
                f"EA-01 dependency purity violation in backend/{path.name}: forbidden third-party imports {sorted(disallowed_tp)}",
            )

        # Verify transitive DAG acyclicity explicitly.
        visiting: set[str] = set()
        visited: set[str] = set()

        def dfs(node: str, trail: list[str]) -> None:
            if node in visiting:
                cycle = " -> ".join([*trail, node])
                self.fail(f"Cyclic dependency detected in backend: {cycle}")
            if node in visited:
                return
            visiting.add(node)
            for nxt in sorted(graph_edges.get(node, ())):
                dfs(nxt, [*trail, node])
            visiting.remove(node)
            visited.add(node)

        for mod in sorted(graph_edges):
            dfs(mod, [])

    def test_ea01_scripts_stdlib_and_boundary_guards(self):
        stdlib = sys.stdlib_module_names
        for filename, allowed_siblings in STDLIB_ONLY_SCRIPTS.items():
            path = SCRIPTS_DIR / filename
            top_level, backend_mods = collect_imports(parse_py(path))
            self.assertEqual(backend_mods, set(), f"scripts/{filename} must stay independent of backend.*")
            non_stdlib = top_level - stdlib - allowed_siblings
            self.assertEqual(
                non_stdlib,
                set(),
                f"scripts/{filename} must use Python stdlib only, found: {sorted(non_stdlib)}",
            )

        for filename in ("import_vastbase.py", "setup_reader.py"):
            path = SCRIPTS_DIR / filename
            _, backend_mods = collect_imports(parse_py(path))
            self.assertTrue(
                backend_mods <= {"vocab"},
                f"scripts/{filename} may only import pure-stdlib backend.vocab, found: {sorted(backend_mods)}",
            )

    # ------------------------------------------------------------------
    # EA-02: Cross-Layer Domain Vocabulary SSOT & Helper Equivalence
    # ------------------------------------------------------------------
    def test_ea02_cross_layer_vocabulary_ssot(self):
        ddl = (SCRIPTS_DIR / "schema-vastbase.sql").read_text(encoding="utf-8")
        sql_types = sql_check_values(ddl, "type")
        sql_reviews = sql_check_values(ddl, "review_status")
        sql_relations = sql_check_values(ddl, "relation")
        sql_qualities = sql_check_values(ddl, "quality_state")
        sql_evidence_kinds = sql_check_values(ddl, "kind")

        self.assertEqual(len(sql_types), 9)
        self.assertEqual(len(sql_relations), 7)
        self.assertEqual(sql_qualities, {"consistent", "conflicting"})
        self.assertEqual(len(sql_evidence_kinds), 5)

        # Backend SSOT parity
        self.assertEqual(set(vocab.TYPES), sql_types, "vocab.TYPES must match schema-vastbase.sql entity.type")
        self.assertEqual(tuple(services.TYPES), tuple(vocab.TYPES), "services.TYPES must alias vocab.TYPES")
        self.assertEqual(set(vocab.RELATIONS), sql_relations, "vocab.RELATIONS must match schema-vastbase.sql edge.relation")
        self.assertEqual(tuple(queries.RELATIONS), tuple(vocab.RELATIONS), "queries.RELATIONS must alias vocab.RELATIONS")
        self.assertEqual(set(graph.TYPE_LABELS), sql_types)
        self.assertEqual(len(set(graph.TYPE_LABELS.values())), 9)
        self.assertEqual(set(vocab.EVIDENCE_KINDS), sql_evidence_kinds)
        for kind in sql_evidence_kinds:
            self.assertIn(f"'{kind}'", queries.EVIDENCE_ORDER)

        # Cross-layer config/connection SSOT identity between backend and runtime scripts
        import import_vastbase
        import project_graph
        import setup_reader
        import verify_environment

        self.assertIs(services.CONNECT_KEYS, vocab.CONNECT_KEYS)
        self.assertIs(import_vastbase.CONNECT_KEYS, vocab.CONNECT_KEYS)
        self.assertIs(setup_reader.CONNECT_KEYS, vocab.CONNECT_KEYS)
        self.assertIs(services.config_dir, vocab.config_dir)
        self.assertIs(import_vastbase.config_dir, vocab.config_dir)
        self.assertIs(import_vastbase.config_path, vocab.config_path)
        self.assertIs(setup_reader.config_path, vocab.config_path)
        self.assertIs(project_graph.config_path, vocab.config_path)
        self.assertIs(verify_environment.config_path, vocab.config_path)

        # Endpoint type constraints parity between prepare_data.py and backend.vocab
        expected_endpoints = parse_endpoint_triples_from_sql(prepare_data.ENDPOINT_CHECK)
        self.assertEqual(len(expected_endpoints), 8)
        self.assertEqual(normalize_endpoint_rules(vocab.ENDPOINT_RULES), expected_endpoints)

        # Entity ID pattern parity
        pattern = re.compile(schemas.ENTITY_PATTERN)
        for dataset in ("bencaodian", "tcm-mkg"):
            for kind in sql_types:
                self.assertRegex(f"{dataset}:{kind}:sample_key.1-A", pattern)
        self.assertIsNone(pattern.fullmatch("other:herb:x"))
        self.assertIsNone(pattern.fullmatch("bencaodian:unknown_type:x"))

        # Prompt vocabulary & numeric cap parity
        query_prompt = (BACKEND_DIR / "prompts" / f"{ai.QUERY_PROMPT}.md").read_text(encoding="utf-8")
        for target in ai.TARGETS:
            self.assertIn(target, query_prompt)
        for field in ai.FIELDS:
            self.assertIn(field, query_prompt)
        for zh_nature in vocab.NATURE_V1:
            self.assertIn(zh_nature, query_prompt)
        for zh_route in vocab.ROUTE_V1:
            self.assertIn(zh_route, query_prompt)

        explain_prompt = (BACKEND_DIR / "prompts" / f"{explain.EXPLAIN_PROMPT}.md").read_text(encoding="utf-8")
        for heading in explain.HEADINGS:
            self.assertIn(heading, explain_prompt)
        for limit_val in (
            explain.MAX_SECTIONS,
            explain.MAX_SENTENCES,
            explain.MAX_SENTENCE_CHARS,
            explain.MAX_CITATIONS,
            explain.MAX_INSUFFICIENT,
            explain.MAX_INSUFFICIENT_CHARS,
        ):
            self.assertIn(str(limit_val), explain_prompt)

        # Frontend vocabulary parity
        labels_ts = FRONTEND_SRC / "labels.ts"
        field_labels_ts = FRONTEND_SRC / "fieldLabels.ts"
        graph_ts = FRONTEND_SRC / "graph.ts"

        self.assertEqual(ts_object_keys(labels_ts, "typeNames"), sql_types)
        self.assertEqual(ts_object_keys(field_labels_ts, "fieldLabels"), sql_types)
        self.assertEqual(ts_object_keys(graph_ts, "typeStyles"), sql_types)
        self.assertEqual(ts_object_keys(graph_ts, "relationStyles"), sql_relations)
        self.assertEqual(ts_object_keys(labels_ts, "reviewNames"), sql_reviews)
        self.assertEqual(ts_object_keys(labels_ts, "evidenceKinds"), sql_evidence_kinds)
        self.assertEqual(ts_object_keys(labels_ts, "roleNames"), set(explain.ROLE_ZH))
        self.assertEqual(ts_object_keys(field_labels_ts, "routeNames"), set(vocab.ROUTE_V1.values()))

        labels_text = labels_ts.read_text(encoding="utf-8")
        section_relations = set(re.findall(r"\{\s*relation:\s*'([A-Z0-9_]+)'", labels_text))
        self.assertEqual(section_relations, sql_relations)

    def test_ea02_normalize_and_json_pointer_equivalence(self):
        samples = [
            "",
            "   ",
            "\u3000四君子汤\u3000",
            "  ＧＡＮ　ＣＡＯ \t\n",
            "Oral / Injection",
            "1F68.1",
            "ﬁﬂ ① ²",
            "黄芪（炙）",
        ]
        for text in samples:
            self.assertEqual(
                import_core.normalize(text),
                queries.normalize_query(text),
                f"Normalization diverged on {text!r}",
            )

        doc = {"a/b": {"~c": [None, "药", 0]}, "~1": "literal", "": 7, "01": "key"}
        for valid_ptr in ("", "/", "/a~1b/~0c/0", "/a~1b/~0c/1", "/a~1b/~0c/2", "/~01", "/01"):
            self.assertEqual(
                import_core.pointer(doc, valid_ptr),
                queries.json_pointer(doc, valid_ptr),
                f"JSON pointer diverged on valid pointer {valid_ptr!r}",
            )

        for invalid_ptr in (
            "bad",
            "/missing",
            "/~2",
            "/~",
            "/a~1b/~0c/-1",
            "/a~1b/~0c/01",
            "/a~1b/~0c/-",
            "/a~1b/~0c/9",
            "/a~1b/~0c/0/x",
            "/a~1b/~0c/١",
        ):
            with self.assertRaises((ValueError, KeyError, IndexError, TypeError), msg=f"import_core accepted {invalid_ptr!r}"):
                import_core.pointer(doc, invalid_ptr)
            with self.assertRaises(services.ServiceError, msg=f"queries.json_pointer accepted {invalid_ptr!r}") as ctx:
                queries.json_pointer(doc, invalid_ptr)
            self.assertEqual(ctx.exception.code, "evidence_pointer_invalid")

    # ------------------------------------------------------------------
    # EA-03: OpenAPI Completeness & Closed Error Code Registry
    # ------------------------------------------------------------------
    def test_ea03_openapi_response_models_and_error_registry(self):
        from fastapi.routing import APIRoute

        api_routes = [r for r in app_module.app.routes if isinstance(r, APIRoute) and r.path.startswith("/api/v1/")]
        self.assertGreaterEqual(len(api_routes), 15)
        for route in api_routes:
            self.assertIsNotNone(
                route.response_model,
                f"EA-03 violation: {sorted(route.methods)} {route.path} lacks an explicit Pydantic response_model",
            )

        spec = app_module.app.openapi()
        for path, methods in spec["paths"].items():
            if not path.startswith("/api/v1/"):
                continue
            for method, operation in methods.items():
                success_code = "201" if "201" in operation["responses"] else "200"
                schema = operation["responses"][success_code]["content"]["application/json"]["schema"]
                self.assertTrue(
                    "$ref" in schema or "anyOf" in schema,
                    f"EA-03 violation: {method.upper()} {path} {success_code} schema is untyped: {schema}",
                )
                for param in operation.get("parameters", []):
                    desc = param.get("description", "")
                    self.assertTrue(
                        any("\u4e00" <= ch <= "\u9fff" for ch in desc),
                        f"Parameter {param.get('name')} on {path} lacks a Chinese description",
                    )

        # Error code registry closure check
        unavailable = getattr(vocab, "UNAVAILABLE_ERRORS", getattr(services, "UNAVAILABLE_ERRORS", None))
        self.assertIsNotNone(unavailable, "UNAVAILABLE_ERRORS registry must be defined in backend.vocab / backend.services")
        unavailable_set = set(unavailable)
        status_map = services.ERROR_STATUS

        self.assertNotIn("model_busy", status_map, "ERROR_STATUS must contain only non-503 mappings")
        self.assertTrue(set(status_map.values()) <= {403, 404, 405, 409, 422, 500, 502})
        self.assertEqual(set(status_map) & unavailable_set, set(), "ERROR_STATUS and UNAVAILABLE_ERRORS must be disjoint")

        known_codes = set(status_map) | unavailable_set | DYNAMIC_CONFIG_ERRORS
        raised_literals: set[str] = set()
        for path in sorted(BACKEND_DIR.glob("*.py")):
            tree = parse_py(path)
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                func_name = (
                    node.func.id
                    if isinstance(node.func, ast.Name)
                    else node.func.attr
                    if isinstance(node.func, ast.Attribute)
                    else None
                )
                if func_name == "ServiceError" and node.args:
                    first = node.args[0]
                    if isinstance(first, ast.Constant) and isinstance(first.value, str):
                        raised_literals.add(first.value)

        unknown = raised_literals - known_codes
        self.assertEqual(
            unknown,
            set(),
            f"Unregistered ServiceError codes raised in backend: {sorted(unknown)}",
        )

    # ------------------------------------------------------------------
    # EA-04: Vastbase SQL Portability, Parameterization, Tx & Config Dir
    # ------------------------------------------------------------------
    def test_ea04_sql_portability_and_parameterization(self):
        sql_files = list(SCRIPTS_DIR.glob("schema*.sql"))
        self.assertEqual(len(sql_files), 3)
        study_ddl = SCRIPTS_DIR / "study_ddl.sql"
        self.assertTrue(study_ddl.is_file(), "M8 study_ddl.sql must exist and pass portability scan")
        for path in (*sql_files, study_ddl):
            content = path.read_text(encoding="utf-8")
            for regex, label in FORBIDDEN_SQL_PATTERNS:
                self.assertIsNone(regex.search(content), f"Non-portable SQL ({label}) in {path.name}")

        for path in sorted(BACKEND_DIR.glob("*.py")):
            tree = parse_py(path)
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    text = node.value
                    for regex, label in FORBIDDEN_SQL_PATTERNS:
                        self.assertIsNone(regex.search(text), f"Non-portable SQL ({label}) in backend/{path.name}")
                    # Any PostgreSQL `::` cast must match the explicit M6 compatibility whitelist.
                    if re.search(r"\bSELECT\b|\bFROM\b|\bWHERE\b", text):
                        scrubbed = ALLOWED_TYPECAST_RE.sub("", text)
                        self.assertNotIn("::", scrubbed, f"Unapproved '::' SQL cast in backend/{path.name}: {text!r}")

                # Check every `.execute(stmt, ...)` call for SQL injection safety.
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "execute"
                    and node.args
                ):
                    stmt = node.args[0]
                    for sub in ast.walk(stmt):
                        self.assertNotIsInstance(
                            sub,
                            ast.JoinedStr,
                            f"Forbidden f-string inside .execute() in backend/{path.name}:{node.lineno}",
                        )
                        if isinstance(sub, ast.BinOp) and isinstance(sub.op, ast.Mod):
                            self.fail(f"Forbidden '%' string formatting inside .execute() in backend/{path.name}:{node.lineno}")

    def test_ea04_no_model_call_inside_relational_transaction(self):
        for path in sorted(BACKEND_DIR.glob("*.py")):
            tree = parse_py(path)
            func_calls: dict[str, set[str]] = {}
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    called: set[str] = set()
                    for sub in ast.walk(node):
                        if isinstance(sub, ast.Call):
                            if isinstance(sub.func, ast.Name):
                                called.add(sub.func.id)
                            elif isinstance(sub.func, ast.Attribute):
                                called.add(sub.func.attr)
                    func_calls[node.name] = called

            def reaches_complete_json(fn_name: str, seen: set[str]) -> bool:
                if fn_name == "complete_json":
                    return True
                if fn_name in seen or fn_name not in func_calls:
                    return False
                seen = seen | {fn_name}
                return any(reaches_complete_json(c, seen) for c in func_calls[fn_name])

            for node in ast.walk(tree):
                if not isinstance(node, ast.With):
                    continue
                is_rel = False
                for item in node.items:
                    ctx = item.context_expr
                    if isinstance(ctx, ast.Call):
                        name = (
                            ctx.func.id
                            if isinstance(ctx.func, ast.Name)
                            else ctx.func.attr
                            if isinstance(ctx.func, ast.Attribute)
                            else ""
                        )
                        if name == "relational":
                            is_rel = True
                if not is_rel:
                    continue
                for body_stmt in node.body:
                    for sub in ast.walk(body_stmt):
                        if isinstance(sub, ast.Call):
                            callee = (
                                sub.func.id
                                if isinstance(sub.func, ast.Name)
                                else sub.func.attr
                                if isinstance(sub.func.Attribute if False else sub.func, ast.Attribute)
                                else ""
                            )
                            self.assertFalse(
                                reaches_complete_json(callee, set()),
                                f"complete_json reachable inside `with relational()` in backend/{path.name}:{sub.lineno}",
                            )

    def test_ea04_config_dir_isolation_in_runtime_scripts(self):
        # Runtime/DB scripts and backend modules must honor QIHUANG_CONFIG_DIR rather than hardcoding `ROOT / "config/..."`.
        targets = [
            *(SCRIPTS_DIR / name for name in (
                "import_vastbase.py", "setup_reader.py", "setup_study.py",
                "project_graph.py", "sync_study_graph.py", "verify_environment.py",
            )),
            *sorted(BACKEND_DIR.glob("*.py")),
        ]
        for path in targets:
            tree = parse_py(path)
            for node in tree.body:
                # Allow the canonical `config_dir` / `config_path` helper inside `backend/vocab.py`.
                if path == BACKEND_DIR / "vocab.py" and isinstance(node, ast.FunctionDef) and node.name in ("config_dir", "config_path"):
                    continue
                segment = ast.get_source_segment(path.read_text(encoding="utf-8"), node) or ""
                self.assertIsNone(
                    re.search(r'\bROOT\s*/\s*f?["\']config\b', segment),
                    f"EA-04 violation: {path.relative_to(ROOT)} bypasses QIHUANG_CONFIG_DIR via hardcoded ROOT / 'config...'",
                )

    # ------------------------------------------------------------------
    # EA-05: Dual SQLite/Vastbase DDL Column Positional Parity & Checks
    # ------------------------------------------------------------------
    def test_ea05_dual_ddl_column_order_and_constraints(self):
        core_ddl = (SCRIPTS_DIR / "schema.sql").read_text(encoding="utf-8")
        shared_ddl = (SCRIPTS_DIR / "schema-vastbase.sql").read_text(encoding="utf-8")
        views_ddl = (SCRIPTS_DIR / "schema-views.sql").read_text(encoding="utf-8")

        with closing(sqlite3.connect(":memory:")) as db1, closing(sqlite3.connect(":memory:")) as db2:
            db1.execute("PRAGMA foreign_keys=ON")
            db2.execute("PRAGMA foreign_keys=ON")
            db1.executescript(core_ddl)
            db2.executescript(shared_ddl)

            tables1 = {r[0] for r in db1.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            tables2 = {r[0] for r in db2.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            expected_tables = {*import_core.TABLES, "build"}
            self.assertEqual(tables1, expected_tables)
            self.assertEqual(tables2, expected_tables)

            # COPY ... FROM STDIN and SELECT * cross-db migration depend on identical column positional order!
            for table in sorted(expected_tables):
                cols1 = [row[1] for row in db1.execute(f"PRAGMA table_info({table})")]
                cols2 = [row[1] for row in db2.execute(f"PRAGMA table_info({table})")]
                self.assertEqual(cols1, cols2, f"Column order mismatch between schema.sql and schema-vastbase.sql on {table}")

            # Constraint rejection checks on shared_ddl
            db2.execute("INSERT INTO dataset VALUES ('d','t','v','https://example.org','CC','attr')")
            for kind in ("formula", "herb"):
                db2.execute(
                    "INSERT INTO source_record VALUES (?,?,?,?,?,?,?)",
                    (f"sr:{kind}", "d", "f.json", "0" * 64, kind, "/0", "{}"),
                )
                db2.execute(
                    "INSERT INTO entity VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (f"d:{kind}:1", "d", kind, "1", kind, "1", None, kind, kind, "{}", f"sr:{kind}", None, "unknown"),
                )
            db2.execute("INSERT INTO edge VALUES ('edge:1','d:formula:1','CONTAINS','d:herb:1','{}','consistent')")
            db2.execute("INSERT INTO evidence VALUES ('ev:1',NULL,'edge:1','sr:formula','','curated',NULL)")

            invalid_statements = (
                # Invalid entity type
                "INSERT INTO entity VALUES ('d:bad:1','d','bad_type','1','x','1',NULL,'x','x','{}','sr:herb',NULL,'unknown')",
                # Invalid review_status
                "INSERT INTO entity VALUES ('d:herb:2','d','herb','2','x','2',NULL,'x','x','{}','sr:herb',NULL,'bad_status')",
                # Invalid relation
                "INSERT INTO edge VALUES ('edge:bad','d:formula:1','KNOWS','d:herb:1','{}','consistent')",
                # Self-loop edge
                "INSERT INTO edge VALUES ('edge:self','d:herb:1','CONTAINS','d:herb:1','{}','consistent')",
                # Duplicate (source_id, relation, target_id)
                "INSERT INTO edge VALUES ('edge:dup','d:formula:1','CONTAINS','d:herb:1','{}','consistent')",
                # Evidence targeting both entity and edge
                "INSERT INTO evidence VALUES ('ev:both','d:herb:1','edge:1','sr:herb','','curated',NULL)",
                # Evidence targeting neither entity nor edge
                "INSERT INTO evidence VALUES ('ev:none',NULL,NULL,'sr:herb','','curated',NULL)",
                # source_quote without excerpt
                "INSERT INTO evidence VALUES ('ev:q',NULL,'edge:1','sr:herb','','source_quote','   ')",
            )
            for sql_stmt in invalid_statements:
                with self.assertRaises(sqlite3.IntegrityError, msg=f"DDL failed to reject: {sql_stmt}"):
                    db2.execute(sql_stmt)

        self.assertIn("CREATE OR REPLACE VIEW v_formula_composition", views_ddl)
        self.assertIn("CREATE OR REPLACE VIEW v_entity_relation_summary", views_ddl)

    # ------------------------------------------------------------------
    # EA-07: CLI Help, 22-File build_id Freeze, Eval Hash & Dataset Licenses
    # ------------------------------------------------------------------
    def test_ea07_readme_cli_help_and_zero_side_effects(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        invocations = re.findall(r"scripts/([a-z0-9_]+\.py)((?:\s+--[a-z0-9-]+(?:\s+\S+)?)*)", readme)
        self.assertTrue(invocations, "No scripts/*.py commands found in README.md")

        script_flags: dict[str, set[str]] = {}
        for script_name, arg_tail in invocations:
            flags = set(re.findall(r"(--[a-z0-9-]+)", arg_tail))
            script_flags.setdefault(script_name, set()).update(flags)

        with tempfile.TemporaryDirectory() as tmp:
            env = {
                k: v
                for k, v in os.environ.items()
                if k not in ("PYTHONPATH", "POSTGRES_DSN", "VASTBASE_DSN", "all_proxy", "ALL_PROXY")
            }
            env["QIHUANG_CONFIG_DIR"] = tmp
            for script_name, flags in sorted(script_flags.items()):
                script_path = SCRIPTS_DIR / script_name
                self.assertTrue(script_path.is_file(), f"README references missing script: {script_name}")
                top_imports, _ = collect_imports(parse_py(script_path))
                self.assertIn(
                    "argparse",
                    top_imports,
                    f"scripts/{script_name} must use argparse so `--help` is side-effect-free",
                )
                proc = subprocess.run(
                    [sys.executable, str(script_path), "--help"],
                    cwd=ROOT,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                self.assertEqual(
                    proc.returncode,
                    0,
                    f"scripts/{script_name} --help exited with {proc.returncode}: {proc.stderr}",
                )
                self.assertIn("usage:", proc.stdout.lower(), f"scripts/{script_name} --help printed no argparse usage")
                self.assertEqual(
                    list(Path(tmp).iterdir()),
                    [],
                    f"scripts/{script_name} --help mutated QIHUANG_CONFIG_DIR!",
                )
                for flag in sorted(flags):
                    self.assertIn(flag, proc.stdout, f"README flag {flag} missing from scripts/{script_name} --help")

    def test_ea07_frozen_build_id_inputs_eval_hash_and_licenses(self):
        # 1. Verify all 22 files participating in the two-stage build_id remain byte-identical.
        _, core_identity, _ = import_core.read_inputs(import_core.RAW, import_core.CURATED)
        self.assertEqual(len(core_identity["input_sha256"]), 12)
        core_build_id = import_core.digest(core_identity)
        self.assertEqual(
            core_build_id,
            EXPECTED_CORE_BUILD_ID,
            "One of the 12 core build_id hashed inputs was modified!",
        )

        tcm_inputs = {
            name: hashlib.sha256((prepare_data.RAW / name).read_bytes()).hexdigest()
            for name in (*prepare_data.FILES, "_record.json")
        }
        self.assertEqual(len(tcm_inputs), 8)
        prep_identity = dict(
            schema_version=2,
            transform_version=prepare_data.VERSION,
            core_build_id=core_build_id,
            input_sha256=tcm_inputs,
            schema_sha256=hashlib.sha256(prepare_data.DDL.read_bytes()).hexdigest(),
            transform_sha256=hashlib.sha256((SCRIPTS_DIR / "prepare_data.py").read_bytes()).hexdigest(),
        )
        main_build_id = import_core.digest(prep_identity)
        self.assertEqual(
            main_build_id,
            EXPECTED_MAIN_BUILD_ID,
            "One of the 22 total build_id hashed inputs was modified!",
        )

        # Verify config/app.example.json stays aligned with main's prepared release build_id.
        app_example = json.loads((ROOT / "config" / "app.example.json").read_text(encoding="utf-8"))
        self.assertEqual(app_example["build_id"], EXPECTED_MAIN_BUILD_ID)
        self.assertEqual(app_example["schema"], "qihuang_" + EXPECTED_MAIN_BUILD_ID[:24])

        # 2. Frozen evaluation test split SHA-256 guard.
        recorded_sha = (ROOT / "eval" / "test.jsonl.sha256").read_text(encoding="utf-8").split()[0]
        actual_sha = hashlib.sha256((ROOT / "eval" / "test.jsonl").read_bytes()).hexdigest()
        self.assertEqual(recorded_sha, EXPECTED_FROZEN_EVAL_SHA256)
        self.assertEqual(actual_sha, EXPECTED_FROZEN_EVAL_SHA256)

        # 3. Open-source dataset attribution & license compliance guard.
        bcd = json.loads((ROOT / "datasets" / "curated" / "bencaodian.json").read_text(encoding="utf-8"))
        self.assertEqual(bcd["id"], "bencaodian")
        self.assertIn("CC BY-SA 4.0", bcd["license_statement"])
        self.assertIn("Bencaodian Editorial", bcd["attribution"])
        self.assertIn("本草典编辑部", bcd["attribution"])
        self.assertIn(
            "CC BY-SA 4.0",
            (ROOT / "datasets" / "raw" / "bencaodian" / "_source-page.md").read_text(encoding="utf-8"),
        )

        tcm = json.loads((ROOT / "datasets" / "raw" / "tcm-mkg" / "_record.json").read_text(encoding="utf-8"))
        self.assertEqual(tcm["doi"], "10.5281/zenodo.13763953")
        self.assertEqual(tcm["metadata"]["license"]["id"], "cc-by-nc-4.0")
        creators = {c["name"] for c in tcm["metadata"]["creators"]}
        self.assertEqual(creators, {"Zeng, Jingqi", "Jia, Xiaobin"})

        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for token in ("CC BY-SA 4.0", "CC BY-NC 4.0", "10.5281/zenodo.13763953", "不构成诊疗建议"):
            self.assertIn(token, readme)


if __name__ == "__main__":
    unittest.main()
