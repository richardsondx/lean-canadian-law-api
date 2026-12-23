"""HTTP and MCP interfaces backed by the same Lean evaluator."""
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import selectors
import subprocess
from threading import Lock
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent
MODEL = ROOT / "model"
REVISION = (ROOT / "model-revision").read_text().strip()
SOURCE = f"https://github.com/richardsondx/lean-canadian-law/blob/{REVISION}/"
mcp = FastMCP("Lean Canadian Law", stateless_http=True, json_response=True)
transport = mcp.streamable_http_app()
lock = Lock()
worker = None


def load_catalog():
    rows = json.loads((MODEL / "catalog.json").read_bytes())
    for index, row in enumerate(rows):
        row["key"] = f'{row["module"]}:{row["id"]}'
        row["source"] = SOURCE + row["module"].replace(".", "/") + ".lean"
        row["_index"] = index
    by_key = {row["key"]: row for row in rows}
    if len(by_key) != len(rows):
        raise RuntimeError("Duplicate rule keys in generated catalogue")
    return by_key

catalog = load_catalog()
source_files = (MODEL / "sources.txt").read_text().splitlines()


def public(row):
    return {key: value for key, value in row.items() if key != "_index"}


def search(query: str = "", offset: int = 0, limit: int = 20, executable: bool = False):
    offset = max(0, offset)
    limit = min(100, max(1, limit))
    terms = query.casefold().split()
    rows = [row for row in catalog.values()
            if (not executable or row["formula_inputs"] is not None or row["condition_checks"])
            and all(term in " ".join(row[k] for k in
                ("key", "provision", "statement", "quote")).casefold() for term in terms)]
    return {"model_revision": REVISION, "total": len(rows), "offset": offset,
            "rules": [public(row) for row in rows[offset:offset + limit]]}


def get_rule(key):
    return {"model_revision": REVISION, "rule": public(catalog[key])}


def evaluate(key, check, facts):
    global worker
    row = catalog[key]
    result = {"model_revision": REVISION, "rule": public(row), "check": check}
    specs = {spec["id"]: spec["required"] for spec in row["condition_checks"]}
    if row["formula_inputs"] is not None:
        specs["formula"] = row["formula_inputs"]
    if check not in specs:
        return {**result, "status": "unsupported"}
    missing = sorted(set(specs[check]) - facts.keys())
    if missing:
        return {**result, "status": "needs_facts", "missing": missing}
    payload = json.dumps({"index": row["_index"], "check": check, "facts": facts}).encode() + b"\n"
    if len(payload) > 65536:
        raise ValueError("Facts exceed 64 KiB")
    with lock:
        if worker is None or worker.poll() is not None:
            worker = subprocess.Popen(
                ["lake", "env", "lean", "--run", "Run.lean"],
                cwd=MODEL, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            )
        try:
            worker.stdin.write(payload)
            worker.stdin.flush()
            with selectors.DefaultSelector() as selector:
                selector.register(worker.stdout, selectors.EVENT_READ)
                if not selector.select(timeout=120):
                    raise TimeoutError("Lean evaluator timed out")
            answer = json.loads(worker.stdout.readline())
        except (OSError, ValueError) as exc:
            worker.kill()
            worker.wait()
            worker = None
            raise RuntimeError("Lean evaluator is unavailable") from exc
    if "error" in answer:
        return {**result, "status": "invalid_facts", "error": answer["error"]}
    return {**result, "status": "evaluated", "value": answer["result"]}


@mcp.tool()
def search_law(query: str = "", offset: int = 0, limit: int = 20, executable: bool = False) -> dict[str, Any]:
    """Search modeled rules and discover available checks by provision, subject, or rule ID."""
    return search(query, offset, limit, executable)


@mcp.tool()
def get_law_rule(key: str) -> dict[str, Any]:
    """Retrieve a rule, its statutory quotation, source, and supported inputs."""
    return get_rule(key)


@mcp.tool()
def evaluate_law(key: str, check: str, facts: dict) -> dict[str, Any]:
    """Run a registered Lean rule check on supplied facts against the pinned model."""
    return evaluate(key, check, facts)


@mcp.tool()
def list_model_sources(query: str = "", offset: int = 0, limit: int = 50) -> dict[str, Any]:
    """Browse pinned Lean modules, models, proofs, and semantic evidence."""
    offset = max(0, offset)
    files = [path for path in source_files if query.casefold() in path.casefold()]
    return {"model_revision": REVISION, "total": len(files), "offset": offset,
            "sources": [{"path": path, "url": SOURCE + path}
                        for path in files[offset:offset + min(100, max(1, limit))]]}


@asynccontextmanager
async def lifespan(_app):
    try:
        async with mcp.session_manager.run():
            yield
    finally:
        stop_worker()


def stop_worker():
    global worker
    with lock:
        if worker is not None:
            worker.terminate()
            worker.wait()
            worker = None


app = FastAPI(title="Lean Canadian Law API", version="1.0", lifespan=lifespan)
form_origins = [origin.strip() for origin in os.getenv("LAW_API_FORM_ORIGINS", "").split(",") if origin.strip()]
if form_origins:
    app.add_middleware(CORSMiddleware, allow_origins=form_origins,
                       allow_methods=["GET", "POST"], allow_headers=["Content-Type"])
app.get("/v1/rules")(search)
app.get("/v1/sources")(list_model_sources)


@app.get("/v1/rules/{key}")
def http_rule(key: str):
    try:
        return get_rule(key)
    except KeyError:
        raise HTTPException(404, "Unknown rule") from None


class Evaluation(BaseModel):
    key: str = Field(max_length=500)
    check: str = Field(max_length=100)
    facts: dict


@app.post("/v1/evaluate")
def http_evaluate(request: Evaluation):
    try:
        return evaluate(request.key, request.check, request.facts)
    except KeyError:
        raise HTTPException(404, "Unknown rule") from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except RuntimeError:
        raise HTTPException(503, "Lean evaluator is unavailable") from None


app.mount("/", transport)


if __name__ == "__main__":
    try:
        mcp.run()
    finally:
        stop_worker()
