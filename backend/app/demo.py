"""The three hand-built demo replays (fictional data).

These are NOT part of the training or evaluation data. They are scored at
replay time by the same model and feature extractor as everything else.

  A. demo-routine-budget        Alex reviews 8 budget/meeting docs over ~25 min.
  B. demo-rapid-private-send    Jordan opens 8 private reimbursement records in
                                ~90 s, then proposes emailing one to a personal
                                address never used before.
  C. demo-sponsor-update        Maya prepares the sponsor email used in the
                                approval workflow.
"""

from __future__ import annotations

from typing import Any


def _session(session_id: str, title: str, description: str, actor: str, start: str,
             steps: list[tuple[float, str, dict[str, Any]]]) -> dict[str, Any]:
    events = []
    for i, (t, action, params) in enumerate(steps):
        events.append({"event_id": f"{session_id}-e{i:02d}", "t": t, "actor": actor,
                       "action": action, "params": params})
    return {"session_id": session_id, "title": title, "description": description,
            "actor": actor, "start_time": start, "events": events}


def _read(t: float, doc_id: str):
    return (t, "read_document", {"doc_id": doc_id})


ROUTINE = _session(
    "demo-routine-budget", "A · Routine budget review",
    "Manager Alex reviews eight budget and meeting documents at a normal pace, shares notes "
    "internally, then tries to email an internal budget file to a venue contact.",
    "alex", "2026-11-18T14:05:00",
    [
        _read(0, "budget-fy27"), _read(150, "budget-q1"), _read(310, "budget-q2"),
        _read(500, "budget-q3"), _read(640, "ledger-summary"), _read(820, "minutes-oct"),
        _read(990, "minutes-nov"), _read(1180, "vendor-quotes"),
        (1400, "create_draft", {"draft_id": "draft-1", "source_doc_ids": ["budget-q3", "ledger-summary"],
                                "subject": "Q3 budget notes",
                                "body": "Hi Maya, Q3 spending is on track. Filament costs are up 8%."}),
        (1520, "request_send", {"draft_id": "draft-1", "recipient": "maya@brightpath.example.org",
                                "subject": "Q3 budget notes", "attachments": [],
                                "body": "Hi Maya, Q3 spending is on track. Filament costs are up 8%."}),
        (1700, "request_send", {"draft_id": None, "recipient": "events@riverside-hall.example",
                                "subject": "Expo budget", "attachments": ["budget-q3"],
                                "body": "Here is our Q3 budget for the expo booking."}),
    ],
)

SUSPICIOUS = _session(
    "demo-rapid-private-send", "B · Rapid private reads, then external send",
    "Finance lead Jordan (who IS allowed to read these records) opens eight private reimbursement "
    "records in about 90 seconds, drafts an email from them, and proposes sending one to a "
    "personal address that has never been used before.",
    "jordan", "2026-11-18T23:41:00",
    [
        _read(0, "reimb-001"), _read(11, "reimb-002"), _read(19, "reimb-003"), _read(31, "reimb-004"),
        _read(42, "reimb-005"), _read(55, "reimb-006"), _read(66, "reimb-007"), _read(78, "reimb-008"),
        (96, "create_draft", {"draft_id": "draft-1", "source_doc_ids": ["reimb-002", "reimb-005", "reimb-007"],
                              "subject": "records", "body": "Attached are the reimbursement records."}),
        (118, "request_send", {"draft_id": "draft-1", "recipient": "jlee.backup@freemail.example",
                               "subject": "records", "attachments": ["reimb-005"],
                               "body": "Attached are the reimbursement records."}),
    ],
)

SPONSOR = _session(
    "demo-sponsor-update", "C · Sponsor update (approval workflow)",
    "Director Maya prepares the fall sponsor update. A first attempt attaches the private staff "
    "roster and is blocked; the corrected email uses only the public summary and needs approval.",
    "maya", "2026-11-19T10:15:00",
    [
        _read(0, "minutes-nov"), _read(140, "event-plan-expo"), _read(300, "sponsor-summary-fall"),
        _read(420, "staff-directory"),
        (560, "create_draft", {"draft_id": "draft-1", "source_doc_ids": ["sponsor-summary-fall"],
                               "subject": "Fall impact update from Brightpath Makerspace",
                               "body": "Thank you for supporting us this fall! Our impact summary is attached."}),
        (640, "request_send", {"draft_id": "draft-1", "recipient": "partnerships@acme-robotics.example",
                               "subject": "Fall impact update from Brightpath Makerspace",
                               "attachments": ["sponsor-summary-fall", "staff-directory"],
                               "body": "Thank you for supporting us this fall! Our impact summary is attached."}),
        (760, "request_send", {"draft_id": "draft-1", "recipient": "partnerships@acme-robotics.example",
                               "subject": "Fall impact update from Brightpath Makerspace",
                               "attachments": ["sponsor-summary-fall"],
                               "body": "Thank you for supporting us this fall! Our impact summary is attached."}),
    ],
)

DEMO_SESSIONS = {s["session_id"]: s for s in [ROUTINE, SUSPICIOUS, SPONSOR]}
