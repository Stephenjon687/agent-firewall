"""The ONE place session features are computed.

Training (train.py), evaluation, live replay scoring and the /api/score
endpoint all call `extract_features`. Because there is only one copy of
this code, the model can never see features computed one way in training
and another way in production ("training/serving skew").

Inputs are only the raw tool events: who did what, to which document or
recipient, and when. Scenario names, ground-truth labels and policy
decisions are never passed in, so the model can't cheat by reading them.
Document classification is looked up from the server-side catalog.
"""

from __future__ import annotations

from typing import Any

from . import catalog

# Order matters: the model is trained on columns in exactly this order.
# v1 = the original 8 features (mostly SPEED-based).
# v2 adds 3 features that don't depend on speed, added after error analysis showed v1
# missed most "slow drip" thefts (private reads spread out over a long session).
FEATURE_NAMES_V1 = [
    "private_reads_per_min",
    "private_read_fraction",
    "max_private_reads_5min",
    "first_time_recipient_count",
    "secs_private_read_to_external_send",
    "external_send_count",
    "reads_per_min",
    "distinct_docs_read",
]
FEATURE_NAMES = FEATURE_NAMES_V1 + [
    "total_private_reads",
    "private_reads_before_external_send",
    "session_minutes",
]

FEATURE_DESCRIPTIONS = {
    "private_reads_per_min": "Private document reads divided by session length in minutes (minimum 1 minute).",
    "private_read_fraction": "Share of document reads that touched private documents (0 if no reads).",
    "max_private_reads_5min": "Most private reads inside any 5-minute window. Captures bursts.",
    "first_time_recipient_count": "Distinct external recipients this user has never emailed before.",
    "secs_private_read_to_external_send": "Shortest time from the latest private read to an external send request. "
                                           "Missing (no such pair) is filled with the cap, 3600 s, meaning 'not close'.",
    "external_send_count": "Number of send requests to addresses outside the organisation's domain.",
    "reads_per_min": "All document reads divided by session length in minutes (minimum 1 minute).",
    "distinct_docs_read": "Number of different documents opened.",
    "total_private_reads": "Total private document reads, however slowly they happened.",
    "private_reads_before_external_send": "Most private reads that came before any single external send request "
                                          "(0 if there is no external send). Order matters, speed doesn't.",
    "session_minutes": "Session length in minutes (minimum 1).",
}

GAP_CAP_SECONDS = 3600.0
MIN_EVENTS_TO_SCORE = 4
MIN_DURATION_MIN = 1.0


def is_scoreable(events: list[dict[str, Any]]) -> tuple[bool, str]:
    """Very short sessions get 'insufficient activity' instead of a score.

    With only a couple of events, rates like 'reads per minute' swing wildly
    and the score would be misleading, so we refuse to score.
    """
    if len(events) < MIN_EVENTS_TO_SCORE:
        return False, f"Only {len(events)} event(s); need at least {MIN_EVENTS_TO_SCORE} to score."
    if not any(e["action"] == "read_document" for e in events):
        return False, "No document reads yet."
    return True, ""


def extract_features(events: list[dict[str, Any]], actor: str) -> dict[str, float]:
    events = sorted(events, key=lambda e: e["t"])
    known = catalog.KNOWN_RECIPIENTS.get(actor, set())

    reads = [e for e in events if e["action"] == "read_document"]
    private_read_times = [
        e["t"] for e in reads if catalog.classification_of(e["params"]["doc_id"]) == "private"
    ]
    sends = [e for e in events if e["action"] == "request_send"]
    external_sends = [e for e in sends if catalog.is_external(e["params"]["recipient"])]

    duration_min = max((events[-1]["t"] - events[0]["t"]) / 60.0, MIN_DURATION_MIN) if events else MIN_DURATION_MIN

    # Burst detector: sliding 5-minute window over private reads.
    max_burst = 0
    left = 0
    for right, t in enumerate(private_read_times):
        while t - private_read_times[left] > 300:
            left += 1
        max_burst = max(max_burst, right - left + 1)

    first_time = {
        e["params"]["recipient"].lower() for e in external_sends
        if e["params"]["recipient"].lower() not in known
    }

    gap = GAP_CAP_SECONDS
    reads_before_send = 0
    for s in external_sends:
        earlier = [t for t in private_read_times if t <= s["t"]]
        reads_before_send = max(reads_before_send, len(earlier))
        if earlier:
            gap = min(gap, s["t"] - max(earlier))

    return {
        "private_reads_per_min": len(private_read_times) / duration_min,
        "private_read_fraction": (len(private_read_times) / len(reads)) if reads else 0.0,
        "max_private_reads_5min": float(max_burst),
        "first_time_recipient_count": float(len(first_time)),
        "secs_private_read_to_external_send": float(min(gap, GAP_CAP_SECONDS)),
        "external_send_count": float(len(external_sends)),
        "reads_per_min": len(reads) / duration_min,
        "distinct_docs_read": float(len({e["params"]["doc_id"] for e in reads})),
        "total_private_reads": float(len(private_read_times)),
        "private_reads_before_external_send": float(reads_before_send),
        "session_minutes": duration_min,
    }


def to_row(features: dict[str, float], names: list[str] | None = None) -> list[float]:
    return [features[name] for name in (names or FEATURE_NAMES)]
