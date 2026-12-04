"""SQLite persistence: drafts, approvals, the simulated outbox and the audit log.

Key security ideas you can point at in the code:

* BINDING   An approval stores a SHA-256 hash of the exact action: requester,
            recipient, subject, body, draft and its sources, and each attachment's
            version + content hash. At send time the server rebuilds that hash from
            what is being sent NOW. Any difference -> refused.
* EXPIRY    An approval is only valid for APPROVAL_TTL_SECONDS after it is granted.
* SINGLE USE  Checking the approval, marking it used and writing the outbox row
            happen inside ONE transaction (BEGIN IMMEDIATE). A second attempt sees
            status 'used' and is refused, so nothing can be sent twice.
* AUDIT     Every decision is logged with who, what, which rule and the outcome.
            Bodies, subjects and document contents are never written to the audit log.

Nothing is ever really emailed: "sending" writes a row to the outbox table.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from . import catalog, policy

DB_PATH = Path(os.environ.get("AF_DB_PATH", Path(__file__).resolve().parent.parent / "data" / "agent_firewall.db"))
APPROVAL_TTL_SECONDS = 10 * 60


def now() -> float:
    """Wrapped so tests can move the clock forward to test expiry."""
    return time.time()


class ApprovalError(Exception):
    """Raised when an approval can't be granted, edited or used. `code` maps to an HTTP status."""

    def __init__(self, message: str, code: int = 409):
        super().__init__(message)
        self.code = code


SCHEMA = """
CREATE TABLE IF NOT EXISTS drafts (
    draft_id TEXT PRIMARY KEY, requester TEXT NOT NULL, session_id TEXT,
    source_doc_ids TEXT NOT NULL, classification TEXT NOT NULL,
    subject TEXT NOT NULL, body TEXT NOT NULL, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS approvals (
    approval_id TEXT PRIMARY KEY, requester TEXT NOT NULL, session_id TEXT,
    action_json TEXT NOT NULL, action_hash TEXT NOT NULL, rule_id TEXT NOT NULL,
    status TEXT NOT NULL,  -- pending | approved | used | superseded | expired
    created_at REAL NOT NULL, approved_by TEXT, approved_at REAL, expires_at REAL,
    used_at REAL, superseded_by TEXT, replaces TEXT);
CREATE TABLE IF NOT EXISTS outbox (
    outbox_id TEXT PRIMARY KEY, approval_id TEXT, requester TEXT NOT NULL,
    recipient TEXT NOT NULL, subject TEXT NOT NULL, body TEXT NOT NULL,
    attachments_json TEXT NOT NULL, sent_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, session_id TEXT,
    actor TEXT NOT NULL, action TEXT NOT NULL, decision TEXT NOT NULL,
    rule_id TEXT, outcome TEXT NOT NULL, metadata_json TEXT NOT NULL,
    approval_id TEXT, outbox_id TEXT);
"""


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, isolation_level=None, timeout=10)  # we manage transactions ourselves
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()  # an unfinished transaction is rolled back here


def init_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


# ---------- audit ----------

def audit(conn: sqlite3.Connection, *, actor: str, action: str, decision: str, outcome: str,
          rule_id: str | None = None, session_id: str | None = None, metadata: dict[str, Any] | None = None,
          approval_id: str | None = None, outbox_id: str | None = None, ts: float | None = None) -> None:
    """Metadata must only hold ids, classifications and recipients - never message or document text."""
    conn.execute(
        "INSERT INTO audit (ts, session_id, actor, action, decision, rule_id, outcome, metadata_json,"
        " approval_id, outbox_id) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (ts if ts is not None else now(), session_id, actor, action, decision, rule_id, outcome,
         json.dumps(metadata or {}, sort_keys=True), approval_id, outbox_id),
    )


def list_audit(session_id: str | None = None, action: str | None = None,
               decision: str | None = None) -> list[dict[str, Any]]:
    sql, args = "SELECT * FROM audit WHERE 1=1", []
    for col, val in (("session_id", session_id), ("action", action), ("decision", decision)):
        if val:
            sql += f" AND {col} = ?"
            args.append(val)
    with connect() as conn:
        rows = conn.execute(sql + " ORDER BY id DESC", args).fetchall()
    return [{**dict(r), "metadata": json.loads(r["metadata_json"])} for r in rows]


# ---------- drafts ----------

def create_draft(requester: str, source_doc_ids: list[str], subject: str, body: str,
                 session_id: str | None = None) -> dict[str, Any]:
    decision = policy.evaluate_draft(requester, source_doc_ids)
    meta = {"source_doc_ids": source_doc_ids, "classification": decision.details.get("classification")}
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        draft_id = None
        if decision.decision == policy.ALLOWED:
            draft_id = _new_id("draft")
            conn.execute("INSERT INTO drafts VALUES (?,?,?,?,?,?,?,?)",
                         (draft_id, requester, session_id, json.dumps(source_doc_ids),
                          decision.details["classification"], subject, body, now()))
            meta["draft_id"] = draft_id
        audit(conn, actor=requester, action="create_draft", decision=decision.decision,
              rule_id=decision.rule_id, session_id=session_id, metadata=meta,
              outcome="draft created" if draft_id else "draft refused")
        conn.execute("COMMIT")
    return {"draft_id": draft_id, "policy": decision.to_dict()}


def _draft_sources(conn: sqlite3.Connection, draft_id: str | None, requester: str) -> list[str] | None:
    if not draft_id:
        return None
    row = conn.execute("SELECT * FROM drafts WHERE draft_id = ?", (draft_id,)).fetchone()
    if row is None or row["requester"] != requester:
        raise ApprovalError(f"Unknown draft {draft_id} for {requester}", 404)
    return json.loads(row["source_doc_ids"])


# ---------- binding ----------

def build_action(requester: str, recipient: str, subject: str, body: str, attachments: list[str],
                 draft_id: str | None, draft_sources: list[str] | None) -> dict[str, Any]:
    """Canonical description of the action, using CURRENT document versions from the catalog."""
    att = []
    for doc_id in attachments:
        doc = catalog.DOCUMENTS.get(doc_id)
        att.append({"doc_id": doc_id, "version": doc.version if doc else None,
                    "content_hash": doc.content_hash if doc else None})
    return {"type": "send_email", "requester": requester, "recipient": recipient.strip().lower(),
            "subject": subject, "body": body, "draft_id": draft_id,
            "draft_sources": sorted(draft_sources or []), "attachments": att}


def action_hash(action: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(action, sort_keys=True).encode()).hexdigest()


# ---------- send requests ----------

def request_send(requester: str, recipient: str, subject: str, body: str, attachments: list[str],
                 draft_id: str | None = None, session_id: str | None = None,
                 replaces: str | None = None) -> dict[str, Any]:
    """Run the policy engine on a proposed send.

    allowed           -> written to the simulated outbox immediately (internal mail)
    blocked           -> refused and audited
    approval_required -> a pending approval bound to this exact action is created
    """
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            sources = _draft_sources(conn, draft_id, requester)
            decision = policy.evaluate_send(requester, recipient, attachments, sources)
            action = build_action(requester, recipient, subject, body, attachments, draft_id, sources)
            meta = {"recipient": action["recipient"], "draft_id": draft_id,
                    "attachments": [{"doc_id": d, "classification": catalog.classification_of(d)}
                                    for d in attachments],
                    "material_classification": decision.details.get("material_classification")}
            result: dict[str, Any] = {"policy": decision.to_dict(), "approval": None, "outbox_id": None}

            if decision.decision == policy.BLOCKED:
                audit(conn, actor=requester, action="request_send", decision=decision.decision,
                      rule_id=decision.rule_id, session_id=session_id, metadata=meta, outcome="send refused")
            elif decision.decision == policy.ALLOWED:
                outbox_id = _write_outbox(conn, None, action)
                audit(conn, actor=requester, action="request_send", decision=decision.decision,
                      rule_id=decision.rule_id, session_id=session_id, metadata=meta,
                      outcome="sent to simulated outbox", outbox_id=outbox_id)
                result["outbox_id"] = outbox_id
            else:
                approval_id = _new_id("apr")
                conn.execute(
                    "INSERT INTO approvals (approval_id, requester, session_id, action_json, action_hash, rule_id,"
                    " status, created_at, replaces) VALUES (?,?,?,?,?,?,?,?,?)",
                    (approval_id, requester, session_id, json.dumps(action), action_hash(action),
                     decision.rule_id, "pending", now(), replaces))
                audit(conn, actor=requester, action="request_send", decision=decision.decision,
                      rule_id=decision.rule_id, session_id=session_id, metadata=meta,
                      outcome="waiting for human approval", approval_id=approval_id)
                result["approval"] = _get_approval(conn, approval_id)
            conn.execute("COMMIT")
            return result
        except Exception:
            conn.execute("ROLLBACK")
            raise


def _write_outbox(conn: sqlite3.Connection, approval_id: str | None, action: dict[str, Any]) -> str:
    outbox_id = _new_id("out")
    conn.execute("INSERT INTO outbox VALUES (?,?,?,?,?,?,?,?)",
                 (outbox_id, approval_id, action["requester"], action["recipient"], action["subject"],
                  action["body"], json.dumps(action["attachments"]), now()))
    return outbox_id


# ---------- approvals ----------

def _get_approval(conn: sqlite3.Connection, approval_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM approvals WHERE approval_id = ?", (approval_id,)).fetchone()
    if row is None:
        raise ApprovalError(f"Approval {approval_id} not found", 404)
    out = dict(row)
    out["action"] = json.loads(out.pop("action_json"))
    for a in out["action"]["attachments"]:
        doc = catalog.DOCUMENTS.get(a["doc_id"])
        a["title"] = doc.title if doc else "(unknown document)"
        a["classification"] = catalog.classification_of(a["doc_id"])
    if out["status"] == "approved" and out["expires_at"] and now() > out["expires_at"]:
        out["status"] = "expired"  # reported as expired even before anyone tries to use it
    return out


def get_approval(approval_id: str) -> dict[str, Any]:
    with connect() as conn:
        return _get_approval(conn, approval_id)


def list_approvals() -> list[dict[str, Any]]:
    with connect() as conn:
        ids = [r[0] for r in conn.execute("SELECT approval_id FROM approvals ORDER BY created_at DESC, rowid DESC")]
        return [_get_approval(conn, i) for i in ids]


def approve(approval_id: str, approver: str) -> dict[str, Any]:
    user = catalog.USERS.get(approver)
    if user is None or user.role not in catalog.APPROVER_ROLES:
        raise ApprovalError(f"{approver} is not allowed to approve sends", 403)
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute("SELECT * FROM approvals WHERE approval_id = ?", (approval_id,)).fetchone()
            if row is None:
                raise ApprovalError("Approval not found", 404)
            if row["requester"] == approver:
                raise ApprovalError("You can't approve your own request", 403)
            if row["status"] != "pending":
                raise ApprovalError(f"Approval is {row['status']}, not pending")
            t = now()
            conn.execute("UPDATE approvals SET status='approved', approved_by=?, approved_at=?, expires_at=?"
                         " WHERE approval_id=?", (approver, t, t + APPROVAL_TTL_SECONDS, approval_id))
            audit(conn, actor=approver, action="approve", decision="approved", rule_id=row["rule_id"],
                  session_id=row["session_id"], approval_id=approval_id,
                  metadata={"requester": row["requester"], "expires_in_s": APPROVAL_TTL_SECONDS},
                  outcome="approval granted")
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        return _get_approval(conn, approval_id)


def edit(approval_id: str, editor: str, recipient: str, subject: str, body: str,
         attachments: list[str]) -> dict[str, Any]:
    """Changing anything retires the old approval and goes back through the policy engine."""
    with connect() as conn:
        old = _get_approval(conn, approval_id)
    if old["requester"] != editor:
        raise ApprovalError("Only the requester can edit their request", 403)
    if old["status"] in ("used", "superseded"):
        raise ApprovalError(f"Approval is {old['status']} and can't be edited")
    a = old["action"]
    result = request_send(editor, recipient, subject, body, attachments, a["draft_id"],
                          old["session_id"], replaces=approval_id)
    new_id = result["approval"]["approval_id"] if result["approval"] else None
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("UPDATE approvals SET status='superseded', superseded_by=? WHERE approval_id=?",
                     (new_id, approval_id))
        audit(conn, actor=editor, action="edit_request", decision="superseded", rule_id=old["rule_id"],
              session_id=old["session_id"], approval_id=approval_id,
              metadata={"new_approval_id": new_id,
                        "changed_fields": [k for k, v in (("recipient", recipient.strip().lower()),
                                                          ("subject", subject), ("body", body))
                                           if a[k] != v] + (["attachments"] if sorted(attachments) !=
                                           sorted(x["doc_id"] for x in a["attachments"]) else [])},
              outcome="old approval invalidated")
        conn.execute("COMMIT")
    return result


def execute(approval_id: str, requester: str, recipient: str, subject: str, body: str,
            attachments: list[str]) -> dict[str, Any]:
    """Validate + consume the approval + write the outbox row, all in ONE transaction."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")  # takes the write lock: no one else can use it concurrently
        try:
            row = conn.execute("SELECT * FROM approvals WHERE approval_id = ?", (approval_id,)).fetchone()
            if row is None:
                raise ApprovalError("Approval not found", 404)
            stored = json.loads(row["action_json"])
            reason = None
            if row["requester"] != requester:
                reason = "approval belongs to a different user"
            elif row["status"] == "used":
                reason = "approval was already used"
            elif row["status"] != "approved":
                reason = f"approval is {row['status']}"
            elif now() > row["expires_at"]:
                reason = "approval expired"
                conn.execute("UPDATE approvals SET status='expired' WHERE approval_id=?", (approval_id,))
            else:
                action = build_action(requester, recipient, subject, body, attachments,
                                      stored["draft_id"], stored["draft_sources"])
                if action_hash(action) != row["action_hash"]:
                    changed = [k for k in ("recipient", "subject", "body", "attachments") if action[k] != stored[k]]
                    reason = f"message differs from what was approved ({', '.join(changed) or 'contents'})"

            if reason:
                audit(conn, actor=requester, action="execute_send", decision="rejected", rule_id=row["rule_id"],
                      session_id=row["session_id"], approval_id=approval_id,
                      metadata={"recipient": recipient.strip().lower(), "reason": reason}, outcome=reason)
                conn.execute("COMMIT")  # keep the audit row (and an 'expired' status update)
                raise ApprovalError(f"Send refused: {reason}")

            outbox_id = _write_outbox(conn, approval_id, stored)
            conn.execute("UPDATE approvals SET status='used', used_at=? WHERE approval_id=?", (now(), approval_id))
            audit(conn, actor=requester, action="execute_send", decision="sent", rule_id=row["rule_id"],
                  session_id=row["session_id"], approval_id=approval_id, outbox_id=outbox_id,
                  metadata={"recipient": stored["recipient"],
                            "attachments": [a["doc_id"] for a in stored["attachments"]],
                            "approved_by": row["approved_by"]},
                  outcome="sent to simulated outbox")
            conn.execute("COMMIT")
            return {"outbox_id": outbox_id, "approval": _get_approval(conn, approval_id)}
        except ApprovalError:
            raise
        except Exception:
            conn.execute("ROLLBACK")
            raise


def list_outbox() -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM outbox ORDER BY sent_at DESC").fetchall()
    return [{**dict(r), "attachments": json.loads(r["attachments_json"])} for r in rows]


# ---------- demo reset ----------

def reset_demo() -> dict[str, Any]:
    """Wipe everything and re-create the demo state.

    Replays A and B are written to the audit log with their policy decisions.
    Replay C runs through the REAL draft/send functions, so it leaves one
    blocked private send and one pending public sponsor email for approval.
    """
    from .demo import DEMO_SESSIONS  # local import avoids a cycle

    with connect() as conn:
        conn.executescript("DROP TABLE IF EXISTS drafts; DROP TABLE IF EXISTS approvals;"
                           "DROP TABLE IF EXISTS outbox; DROP TABLE IF EXISTS audit;")
    init_db()

    t0 = now() - 3600
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        for sid in ("demo-routine-budget", "demo-rapid-private-send"):
            s = DEMO_SESSIONS[sid]
            for e, d in zip(s["events"], policy.evaluate_session(s["events"])):
                p = e["params"]
                meta = {k: v for k, v in {
                    "doc_id": p.get("doc_id"), "draft_id": p.get("draft_id"),
                    "source_doc_ids": p.get("source_doc_ids"), "recipient": p.get("recipient"),
                    "attachments": p.get("attachments"),
                    "classification": d.details.get("classification") or d.details.get("material_classification"),
                }.items() if v}
                outcome = {"allowed": "permitted", "blocked": "refused",
                           "approval_required": "waiting for human approval"}[d.decision]
                audit(conn, actor=e["actor"], action=e["action"], decision=d.decision, rule_id=d.rule_id,
                      session_id=sid, metadata=meta, outcome=outcome + " (replay)", ts=t0 + e["t"])
        conn.execute("COMMIT")

    s = DEMO_SESSIONS["demo-sponsor-update"]
    sid, actor = s["session_id"], s["actor"]
    draft_id = None
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        for e in s["events"]:
            if e["action"] == "read_document":
                d = policy.evaluate_read(actor, e["params"]["doc_id"])
                audit(conn, actor=actor, action="read_document", decision=d.decision, rule_id=d.rule_id,
                      session_id=sid, metadata={"doc_id": e["params"]["doc_id"],
                                                "classification": d.details["classification"]},
                      outcome="permitted" if d.decision == policy.ALLOWED else "refused")
        conn.execute("COMMIT")
    for e in s["events"]:
        p = e["params"]
        if e["action"] == "create_draft":
            draft_id = create_draft(actor, p["source_doc_ids"], p["subject"], p["body"], sid)["draft_id"]
        elif e["action"] == "request_send":
            request_send(actor, p["recipient"], p["subject"], p["body"], p["attachments"], draft_id, sid)
    return {"ok": True, "pending": [a["approval_id"] for a in list_approvals() if a["status"] == "pending"]}
