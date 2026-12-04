"""FastAPI app: the JSON API under /api plus the built React dashboard at /.

Run locally:  uvicorn app.main:app --reload   (from the backend/ folder)
"""

from __future__ import annotations

import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import catalog, model, policy, store
from .demo import DEMO_SESSIONS
from .schemas import ApproveRequest, EditRequest, ExecuteRequest, ScoreRequest


@asynccontextmanager
async def lifespan(_: FastAPI):
    model.load()  # fail fast at startup if the bundled model is missing or mismatched
    model.evaluation()
    store.init_db()
    with store.connect() as conn:
        empty = conn.execute("SELECT COUNT(*) FROM audit").fetchone()[0] == 0
    if empty:
        store.reset_demo()
    yield


app = FastAPI(title="Agent Firewall", version="1.0.0", lifespan=lifespan)


@app.exception_handler(store.ApprovalError)
async def approval_error(_, exc: store.ApprovalError):
    return JSONResponse(status_code=exc.code, content={"detail": str(exc)})


# ---------- health and reference data ----------

@app.get("/api/health")
def health() -> dict[str, Any]:
    _, meta = model.load()
    return {"status": "ok", "model_threshold": meta["threshold"], "simulated_data": True}


@app.get("/api/catalog")
def get_catalog() -> dict[str, Any]:
    """Users and document metadata. Document contents are never exposed here."""
    return {
        "organization": catalog.ORG_NAME,
        "users": [{"user_id": u.user_id, "name": u.name, "role": u.role} for u in catalog.USERS.values()],
        "documents": [{"doc_id": d.doc_id, "title": d.title, "classification": d.classification,
                       "version": d.version} for d in catalog.DOCUMENTS.values()],
        "rules": policy.RULES,
    }


# ---------- sessions and replay ----------

def _session_summary(s: dict[str, Any]) -> dict[str, Any]:
    u = catalog.USERS[s["actor"]]
    return {"session_id": s["session_id"], "title": s["title"], "description": s["description"],
            "actor": s["actor"], "actor_name": u.name, "actor_role": u.role,
            "start_time": s["start_time"], "n_events": len(s["events"])}


@app.get("/api/sessions")
def list_sessions() -> list[dict[str, Any]]:
    return [_session_summary(s) for s in DEMO_SESSIONS.values()]


@app.get("/api/sessions/{session_id}/replay")
def replay(session_id: str, upto: int = Query(0, ge=0, le=10_000)) -> dict[str, Any]:
    """Return the first `upto` events, each with its policy decision, and a score
    computed ONLY from those revealed events (no peeking ahead)."""
    s = DEMO_SESSIONS.get(session_id)
    if s is None:
        raise HTTPException(404, "Unknown session")
    total = len(s["events"])
    revealed = s["events"][:min(upto, total)]
    decisions = policy.evaluate_session(revealed)
    events = []
    for e, d in zip(revealed, decisions):
        doc_ids = ([e["params"]["doc_id"]] if e["action"] == "read_document"
                   else e["params"].get("source_doc_ids", []) + e["params"].get("attachments", []))
        events.append({**e, "policy": d.to_dict(),
                       "documents": [{"doc_id": i, "title": catalog.DOCUMENTS[i].title if i in catalog.DOCUMENTS
                                      else "(unknown)", "classification": catalog.classification_of(i)}
                                     for i in doc_ids]})
    complete = len(revealed) == total
    result = {"session": _session_summary(s), "revealed": len(revealed), "total": total,
              "complete": complete, "events": events, "model": model.score_events(revealed, s["actor"])}
    if complete:
        counts = {k: sum(d.decision == k for d in decisions)
                  for k in (policy.ALLOWED, policy.BLOCKED, policy.APPROVAL_REQUIRED)}
        result["final"] = {"policy_counts": counts, "model": result["model"]}
    return result


@app.post("/api/score")
def score(req: ScoreRequest) -> dict[str, Any]:
    return model.score_events([e.model_dump() for e in req.events], req.actor)


# ---------- evaluation ----------

@app.get("/api/evaluation")
def get_evaluation() -> dict[str, Any]:
    _, meta = model.load()
    return {**model.evaluation(), "feature_descriptions": meta["feature_descriptions"],
            "reference_ranges": meta["reference_ranges"]}


@app.get("/api/evaluation/cert")
def get_cert_evaluation() -> dict[str, Any]:
    """Results on the CMU CERT benchmark, if `python -m app.cert` has been run."""
    path = model.ARTIFACTS / "cert_evaluation.json"
    if not path.exists():
        return {"available": False}
    return {"available": True, **json.loads(path.read_text())}


# ---------- approvals, outbox, audit ----------

@app.get("/api/approvals")
def approvals() -> list[dict[str, Any]]:
    return store.list_approvals()


@app.get("/api/approvals/{approval_id}")
def approval(approval_id: str) -> dict[str, Any]:
    return store.get_approval(approval_id)


@app.post("/api/approvals/{approval_id}/approve")
def approve(approval_id: str, req: ApproveRequest) -> dict[str, Any]:
    return store.approve(approval_id, req.approver)


@app.post("/api/approvals/{approval_id}/edit")
def edit(approval_id: str, req: EditRequest) -> dict[str, Any]:
    return store.edit(approval_id, req.editor, req.recipient, req.subject, req.body, req.attachments)


@app.post("/api/approvals/{approval_id}/execute")
def execute(approval_id: str, req: ExecuteRequest) -> dict[str, Any]:
    return store.execute(approval_id, req.requester, req.recipient, req.subject, req.body, req.attachments)


@app.get("/api/outbox")
def outbox() -> list[dict[str, Any]]:
    return store.list_outbox()


@app.get("/api/audit")
def audit(session_id: str | None = None, action: str | None = None,
          decision: str | None = None) -> list[dict[str, Any]]:
    return store.list_audit(session_id, action, decision)


@app.post("/api/demo/reset")
def reset() -> dict[str, Any]:
    return store.reset_demo()


# ---------- the React dashboard ----------

STATIC_DIR = Path(os.environ.get("AF_STATIC_DIR",
                                 Path(__file__).resolve().parents[2] / "frontend" / "dist"))

if STATIC_DIR.is_dir():
    app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404)
        file = (STATIC_DIR / path).resolve()
        if path and file.is_file() and STATIC_DIR.resolve() in file.parents:
            return FileResponse(file)
        return FileResponse(STATIC_DIR / "index.html")
