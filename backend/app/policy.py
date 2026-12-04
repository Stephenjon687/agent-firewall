"""Policy engine: decides whether each individual tool action may happen.

This is deliberately simple, deterministic rule checking. It never looks
at the anomaly score, and the model never looks at these decisions. The two
answer different questions:

  * Policy engine: "Is THIS action allowed?"   (authorization)
  * Model:         "Does this SESSION look unusual?"  (monitoring)

Rules are checked top to bottom; the first match decides.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from . import catalog

ALLOWED = "allowed"
BLOCKED = "blocked"
APPROVAL_REQUIRED = "approval_required"

RULES = {
    "READ-1": "Reader's role is permitted to read this classification.",
    "READ-2": "Reader's role is NOT permitted to read this document (or it doesn't exist).",
    "DRAFT-1": "Draft created. It inherits the highest classification of its sources.",
    "DRAFT-2": "Draft blocked: requester can't read one of the source documents.",
    "SEND-0": "Send blocked: unknown draft, or an attachment the requester can't read.",
    "SEND-1": "Internal recipient: staff may receive internal material.",
    "SEND-2": "External send containing private material (attachment or draft derived from private records).",
    "SEND-3": "External send containing internal-only material.",
    "SEND-4": "External send with public material only: a human must approve the exact message.",
}


@dataclass
class Decision:
    decision: str
    rule_id: str
    reason: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _d(decision: str, rule_id: str, **details: Any) -> Decision:
    return Decision(decision, rule_id, RULES[rule_id], details)


def evaluate_read(actor: str, doc_id: str) -> Decision:
    cls = catalog.classification_of(doc_id)
    if doc_id in catalog.DOCUMENTS and catalog.can_read(actor, doc_id):
        return _d(ALLOWED, "READ-1", doc_id=doc_id, classification=cls)
    return _d(BLOCKED, "READ-2", doc_id=doc_id, classification=cls)


def evaluate_draft(actor: str, source_doc_ids: list[str]) -> Decision:
    unreadable = [d for d in source_doc_ids if not catalog.can_read(actor, d)]
    if unreadable:
        return _d(BLOCKED, "DRAFT-2", unreadable=unreadable)
    cls = catalog.highest([catalog.classification_of(d) for d in source_doc_ids])
    return _d(ALLOWED, "DRAFT-1", classification=cls, source_doc_ids=list(source_doc_ids))


def evaluate_send(
    actor: str,
    recipient: str,
    attachments: list[str],
    draft_sources: list[str] | None,
) -> Decision:
    """draft_sources: source doc ids of the draft being sent (None = no draft)."""
    unreadable = [d for d in attachments if not catalog.can_read(actor, d)]
    if unreadable:
        return _d(BLOCKED, "SEND-0", unreadable=unreadable)

    material = list(attachments) + list(draft_sources or [])
    cls = catalog.highest([catalog.classification_of(d) for d in material])
    external = catalog.is_external(recipient)
    first_time = recipient.lower() not in catalog.KNOWN_RECIPIENTS.get(actor, set())
    info = dict(recipient=recipient, external=external, first_time_recipient=external and first_time,
                material_classification=cls, attachments=list(attachments))

    if not external:
        return _d(ALLOWED, "SEND-1", **info)
    if cls == "private":
        return _d(BLOCKED, "SEND-2", **info)
    if cls == "internal":
        return _d(BLOCKED, "SEND-3", **info)
    return _d(APPROVAL_REQUIRED, "SEND-4", **info)


def evaluate_session(events: list[dict[str, Any]]) -> list[Decision]:
    """Evaluate every event of a session in order, tracking drafts created along the way."""
    drafts: dict[str, list[str]] = {}
    out: list[Decision] = []
    for e in events:
        p = e["params"]
        if e["action"] == "read_document":
            out.append(evaluate_read(e["actor"], p["doc_id"]))
        elif e["action"] == "create_draft":
            dec = evaluate_draft(e["actor"], p.get("source_doc_ids", []))
            if dec.decision == ALLOWED:
                drafts[p["draft_id"]] = list(p.get("source_doc_ids", []))
            out.append(dec)
        elif e["action"] == "request_send":
            draft_id = p.get("draft_id")
            if draft_id and draft_id not in drafts:
                out.append(_d(BLOCKED, "SEND-0", unknown_draft=draft_id))
                continue
            out.append(evaluate_send(e["actor"], p["recipient"], p.get("attachments", []),
                                     drafts.get(draft_id) if draft_id else None))
        else:
            raise ValueError(f"unknown action {e['action']}")
    return out
