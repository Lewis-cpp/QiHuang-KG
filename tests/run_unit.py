"""Run the zero-mutation behavioral, contract, and frontend baseline suite.

Usage:
    env -u PYTHONPATH -u all_proxy -u ALL_PROXY .venv/bin/python tests/run_unit.py [--skip-pipeline]

Guarantees:
- Never invokes live LLM endpoints (model.json is not required; all AI calls are mocked).
- Never mutates PostgreSQL (uses read-only qihuang_reader) or Neo4j (write drills remain gated off).
- Never writes outside temporary directories (except `npm run build` updating gitignored `frontend/dist/`).
"""

import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STRIP_ENV = (
    "PYTHONPATH",
    "all_proxy",
    "ALL_PROXY",
    "http_proxy",
    "https_proxy",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "POSTGRES_DSN",
    "VASTBASE_DSN",
    "QIHUANG_TEST_DSN",
    "QIHUANG_ALLOW_NEO4J_WRITE",
)

CORE_MODULES = (
    "tests.test_database_config",
    "tests.test_import_core",
    "tests.test_data_pipeline",
    "tests.test_project_graph",
    "tests.test_app",
    "tests.test_api",
    "tests.test_ai",
    "tests.test_explain",
    "tests.test_eval_sets",
    "tests.test_deploy",
)


def discover_modules(skip_pipeline: bool) -> list[str]:
    ordered = list(CORE_MODULES)
    discovered = sorted(
        f"tests.{path.stem}"
        for path in (ROOT / "tests").glob("test_*.py")
        if f"tests.{path.stem}" not in ordered
    )
    modules = ordered + discovered
    if skip_pipeline:
        modules = [m for m in modules if m != "tests.test_data_pipeline"]
    return modules


def clean_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in STRIP_ENV}
    env["PYTHONUTF8"] = "1"
    return env


def run_step(label: str, cmd: list[str], env: dict[str, str]) -> float:
    print(f"== {label}: {' '.join(cmd)}", flush=True)
    started = time.perf_counter()
    result = subprocess.run(cmd, cwd=ROOT, env=env)
    elapsed = time.perf_counter() - started
    if result.returncode != 0:
        raise SystemExit(f"FAILED ({result.returncode}) in {elapsed:.2f}s: {label}")
    print(f"-- OK ({elapsed:.2f}s)\n", flush=True)
    return elapsed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-pipeline", action="store_true",
                        help="Skip full 199k-record TSV staging rebuild in test_data_pipeline")
    args = parser.parse_args()

    env = clean_env()
    timings: list[tuple[str, float]] = []
    total_started = time.perf_counter()

    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm") or "npm"
    timings.append(("frontend:build", run_step("frontend build & vue-tsc", [npm, "--prefix", "frontend", "run", "build"], env)))
    timings.append(("frontend:test", run_step("frontend node --test", [npm, "--prefix", "frontend", "test"], env)))

    modules = discover_modules(args.skip_pipeline)
    for mod in modules:
        timings.append((mod, run_step(mod, [sys.executable, "-m", "unittest", "-v", mod], env)))

    total_elapsed = time.perf_counter() - total_started
    print("=== BASELINE VERIFICATION SUMMARY ===")
    for name, sec in timings:
        print(f"  {name:32s} {sec:6.2f}s")
    print(f"  {'TOTAL':32s} {total_elapsed:6.2f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
