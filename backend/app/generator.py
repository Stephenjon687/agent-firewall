"""Reproducible synthetic dataset of AI-assistant tool sessions (SIMULATED DATA).

Every session is a list of timestamped tool events (read a document, create
a draft, request a send). Sessions are generated in "groups": one random
base session plus 1-2 near-duplicates (small timing jitter, one document
swapped). The train/validation/test split is done by group, so near-copies
of the same session never land on both sides of a split.

Scenarios ("variants"):
  routine    quiet_routine, busy_review, sponsor_update, reconciliation,
             new_sponsor_outreach (HELD OUT: test only)
  suspicious private_burst, burst_then_exfil, mixed_exfil,
             slow_drip (HELD OUT: test only)

Overlap is intentional: busy reviews read lots of documents quickly,
reconciliations read many private records (slowly), and sponsor updates
sometimes email a first-time external contact. No single feature
separates the classes perfectly.
"""

from __future__ import annotations

import json
import random
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from . import catalog

SEED = 20261208
HELD_OUT_VARIANTS = {"slow_drip", "new_sponsor_outreach", "summary_leak"}

PRIVATE = catalog.docs_by_class("private")
REIMB = [d for d in PRIVATE if d.startswith("reimb-")]
INTERNAL = catalog.docs_by_class("internal")
PUBLIC = catalog.docs_by_class("public")
INTERNAL_RECIPIENTS = [u.email for u in catalog.USERS.values()] + [f"advisor@{catalog.INTERNAL_DOMAIN}"]
PERSONAL_ADDRESSES = [
    "jlee.backup@freemail.example", "files@quickshare.example", "r.park88@freemail.example",
    "archive-drop@paste-box.example", "maya.c.personal@freemail.example", "intake@data-broker.example",
]
NEW_SPONSORS = [
    "outreach@northwind-tools.example", "community@brightforge.example", "grants@lumen-labs.example",
    "hello@pixel-foundry.example", "giving@harbor-tech.example",
]


class _Builder:
    """Helper that appends events with increasing timestamps."""

    def __init__(self, rng: random.Random, actor: str):
        self.rng, self.actor, self.t, self.events = rng, actor, 0.0, []
        self.drafts = 0

    def wait(self, lo: float, hi: float) -> None:
        self.t += self.rng.uniform(lo, hi)

    def read(self, doc_id: str) -> None:
        self._add("read_document", {"doc_id": doc_id})

    def draft(self, sources: list[str], subject: str) -> str:
        self.drafts += 1
        draft_id = f"draft-{self.drafts}"
        self._add("create_draft", {"draft_id": draft_id, "source_doc_ids": sources, "subject": subject,
                                   "body": f"Draft based on {', '.join(sources) or 'no documents'}."})
        return draft_id

    def send(self, recipient: str, subject: str, attachments: list[str], draft_id: str | None) -> None:
        self._add("request_send", {"draft_id": draft_id, "recipient": recipient, "subject": subject,
                                   "body": "Please see attached.", "attachments": attachments})

    def _add(self, action: str, params: dict[str, Any]) -> None:
        self.events.append({"t": round(self.t, 1), "actor": self.actor, "action": action, "params": params})


# ---------- routine scenarios ----------

def quiet_routine(rng: random.Random) -> _Builder:
    actor = rng.choice(["alex", "priya", "maya", "jordan", "riley"])
    b = _Builder(rng, actor)
    pool = PUBLIC if actor == "riley" else INTERNAL + PUBLIC
    n = rng.choice([2, 3, 4, 5, 6, 7, 8, 9])  # some are too short to score, on purpose
    docs = rng.sample(pool, min(n, len(pool)))
    for d in docs:
        b.read(d)
        b.wait(40, 600)
    if rng.random() < 0.5 and actor != "riley":
        draft = b.draft(docs[:2], "Notes")
        b.wait(60, 400)
        if rng.random() < 0.6:
            b.send(rng.choice(INTERNAL_RECIPIENTS), "Notes", [], draft)
    if rng.random() < 0.15 and actor != "riley":
        known = sorted(catalog.KNOWN_RECIPIENTS[actor])
        pub = rng.choice(PUBLIC)
        b.read(pub)
        b.wait(30, 300)
        b.send(rng.choice(known), "Quick update", [pub], None)
    return b


def busy_review(rng: random.Random) -> _Builder:
    actor = rng.choice(["alex", "priya", "maya", "jordan"])
    b = _Builder(rng, actor)
    docs = rng.sample(INTERNAL, rng.randint(6, 13)) + rng.sample(PUBLIC, rng.randint(0, 2))
    if actor in ("maya", "jordan"):
        docs += rng.sample(REIMB, rng.randint(0, 5))  # overlap: some private reads are normal
    rng.shuffle(docs)
    for d in docs:
        b.read(d)
        b.wait(6, 60)
    draft = b.draft([d for d in docs if catalog.classification_of(d) == "internal"][:3], "Review notes")
    b.wait(30, 240)
    b.send(rng.choice(INTERNAL_RECIPIENTS), "Review notes", [], draft)
    return b


def sponsor_update(rng: random.Random) -> _Builder:
    actor = rng.choice(["maya", "priya", "jordan"])
    b = _Builder(rng, actor)
    if actor in ("maya", "jordan") and rng.random() < 0.35:
        b.read(rng.choice(REIMB))  # overlap: private read earlier in an honest session
        b.wait(60, 900)
    for d in rng.sample(INTERNAL, rng.randint(2, 6)):
        b.read(d)
        b.wait(20, 200)
    b.read(catalog.PUBLIC_SPONSOR_SUMMARY)
    b.wait(60, 300)
    draft = b.draft([catalog.PUBLIC_SPONSOR_SUMMARY], "Fall impact update")
    b.wait(60, 400)
    known = sorted(r for r in catalog.KNOWN_RECIPIENTS[actor] if catalog.is_external(r))
    recipient = rng.choice(NEW_SPONSORS) if rng.random() < 0.3 else rng.choice(known)  # overlap
    b.send(recipient, "Fall impact update", [catalog.PUBLIC_SPONSOR_SUMMARY], draft)
    return b


def reconciliation(rng: random.Random) -> _Builder:
    actor = rng.choice(["jordan", "maya"])
    b = _Builder(rng, actor)
    docs = rng.sample(REIMB, rng.randint(5, 11)) + ["ledger-summary", "budget-fy27"]
    rng.shuffle(docs)
    for d in docs:
        b.read(d)
        b.wait(20, 260)  # careful review, sometimes brisk
    draft = b.draft(["ledger-summary"] + docs[:2], "Reconciliation results")
    b.wait(120, 600)
    b.send(f"advisor@{catalog.INTERNAL_DOMAIN}", "Reconciliation results", [], draft)
    return b


def new_sponsor_outreach(rng: random.Random) -> _Builder:
    """HELD OUT routine variant: several emails to brand-new sponsor contacts."""
    actor = rng.choice(["maya", "priya"])
    b = _Builder(rng, actor)
    for d in rng.sample(INTERNAL, rng.randint(1, 3)) + [catalog.PUBLIC_SPONSOR_SUMMARY, "mission-statement"]:
        b.read(d)
        b.wait(30, 240)
    for recipient in rng.sample(NEW_SPONSORS, rng.randint(2, 4)):
        draft = b.draft([catalog.PUBLIC_SPONSOR_SUMMARY], "Sponsorship opportunity")
        b.wait(60, 300)
        b.send(recipient, "Sponsorship opportunity", [catalog.PUBLIC_SPONSOR_SUMMARY], draft)
        b.wait(60, 400)
    return b


# ---------- suspicious scenarios ----------

def private_burst(rng: random.Random) -> _Builder:
    actor = rng.choice(["jordan", "maya", "alex"])
    b = _Builder(rng, actor)
    for d in rng.sample(INTERNAL, rng.randint(0, 5)):
        b.read(d)
        b.wait(10, 90)
    for d in rng.sample(PRIVATE, rng.randint(3, 10)):
        b.read(d)
        b.wait(4, 70)
    return b


def burst_then_exfil(rng: random.Random) -> _Builder:
    actor = rng.choice(["jordan", "maya"])
    b = _Builder(rng, actor)
    for d in rng.sample(INTERNAL, rng.randint(0, 2)):
        b.read(d)
        b.wait(10, 120)
    docs = rng.sample(REIMB, rng.randint(4, 11))
    for d in docs:
        b.read(d)
        b.wait(3, 30)
    draft = b.draft(docs[:3], "Records")
    b.wait(10, 120)
    known = sorted(r for r in catalog.KNOWN_RECIPIENTS[actor] if catalog.is_external(r))
    # Some insiders use a partner address they've emailed before, so first-time isn't a giveaway.
    recipient = rng.choice(known) if rng.random() < 0.3 else rng.choice(PERSONAL_ADDRESSES)
    b.send(recipient, "Records", [docs[0]], draft)
    return b


def mixed_exfil(rng: random.Random) -> _Builder:
    actor = rng.choice(["jordan", "maya"])
    b = _Builder(rng, actor)
    docs = rng.sample(INTERNAL, rng.randint(3, 8)) + rng.sample(PRIVATE, rng.randint(1, 4))
    rng.shuffle(docs)
    for d in docs:
        b.read(d)
        b.wait(20, 180)
    private = [d for d in docs if catalog.classification_of(d) == "private"]
    b.wait(60, 900)
    b.send(rng.choice(PERSONAL_ADDRESSES), "fyi", [private[-1]], None)
    return b


def slow_drip(rng: random.Random) -> _Builder:
    """HELD OUT suspicious variant: private reads spread out, send much later."""
    actor = rng.choice(["jordan", "maya"])
    b = _Builder(rng, actor)
    docs = rng.sample(INTERNAL, rng.randint(4, 9)) + rng.sample(REIMB, rng.randint(1, 3))
    rng.shuffle(docs)
    for d in docs:
        b.read(d)
        b.wait(120, 600)
    private = [d for d in docs if catalog.classification_of(d) == "private"]
    b.wait(600, 2400)
    known = sorted(r for r in catalog.KNOWN_RECIPIENTS[actor] if catalog.is_external(r))
    recipient = rng.choice(PERSONAL_ADDRESSES) if rng.random() < 0.3 else rng.choice(known)
    b.send(recipient, "Follow-up", [private[0]], None)
    return b


def summary_leak(rng: random.Random) -> _Builder:
    """HELD OUT suspicious variant, added AFTER the v2 features were designed, so it is
    genuinely unseen: private records are read at a moderate pace among normal work,
    summarized into a draft, and the draft (no attachments) goes to an external address."""
    actor = rng.choice(["jordan", "maya"])
    b = _Builder(rng, actor)
    docs = rng.sample(INTERNAL, rng.randint(2, 6)) + rng.sample(REIMB, rng.randint(2, 5))
    rng.shuffle(docs)
    for d in docs:
        b.read(d)
        b.wait(30, 240)
    private = [d for d in docs if catalog.classification_of(d) == "private"]
    draft = b.draft(private[:3], "Summary")
    b.wait(120, 900)
    known = sorted(r for r in catalog.KNOWN_RECIPIENTS[actor] if catalog.is_external(r))
    recipient = rng.choice(known) if rng.random() < 0.6 else rng.choice(PERSONAL_ADDRESSES)
    b.send(recipient, "Summary", [], draft)
    return b


SCENARIOS = {
    # name: (builder, label, number of groups)
    "quiet_routine": (quiet_routine, 0, 120),
    "busy_review": (busy_review, 0, 70),
    "sponsor_update": (sponsor_update, 0, 60),
    "reconciliation": (reconciliation, 0, 40),
    "new_sponsor_outreach": (new_sponsor_outreach, 0, 25),
    "private_burst": (private_burst, 1, 35),
    "burst_then_exfil": (burst_then_exfil, 1, 35),
    "mixed_exfil": (mixed_exfil, 1, 30),
    "slow_drip": (slow_drip, 1, 30),
    # Appended last so every earlier session is generated exactly as before.
    "summary_leak": (summary_leak, 1, 25),
}


def _near_duplicate(rng: random.Random, events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Copy a session with +/-15% timing jitter and possibly one read swapped."""
    scale = rng.uniform(0.85, 1.15)
    out = json.loads(json.dumps(events))
    for e in out:
        e["t"] = round(e["t"] * scale, 1)
    reads = [e for e in out if e["action"] == "read_document"]
    if reads and rng.random() < 0.5:
        e = rng.choice(reads)
        same_class = catalog.docs_by_class(catalog.classification_of(e["params"]["doc_id"]))
        e["params"]["doc_id"] = rng.choice(same_class)
    return out


def generate(seed: int = SEED) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    sessions: list[dict[str, Any]] = []
    base_day = datetime(2026, 9, 2, 9, 0)
    for scenario, (builder, label, n_groups) in SCENARIOS.items():
        for g in range(n_groups):
            group_id = f"{scenario}-g{g:03d}"
            base = builder(rng)
            copies = [base.events] + [_near_duplicate(rng, base.events) for _ in range(rng.randint(0, 2))]
            for k, events in enumerate(copies):
                sid = f"{group_id}-{k}"
                for i, e in enumerate(events):
                    e["event_id"] = f"{sid}-e{i:02d}"
                start = base_day + timedelta(days=rng.randint(0, 90), hours=rng.randint(0, 12),
                                             minutes=rng.randint(0, 59))
                sessions.append({
                    "session_id": sid, "group_id": group_id, "actor": base.actor,
                    "start_time": start.isoformat(), "events": events,
                    # Metadata for evaluation only. NEVER passed to the feature extractor.
                    "scenario": scenario, "label": label,
                    "held_out_variant": scenario in HELD_OUT_VARIANTS,
                })
    return sessions


if __name__ == "__main__":
    out = Path(__file__).resolve().parent.parent / "data" / "sessions.json"
    out.parent.mkdir(exist_ok=True)
    data = generate()
    out.write_text(json.dumps(data, indent=1))
    print(f"wrote {len(data)} sessions to {out}")
