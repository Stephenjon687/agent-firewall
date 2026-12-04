"""Loads the bundled model artifacts once and scores sessions.

The score is an ANOMALY score ("how unusual is this compared with routine
training sessions"), not a probability of attack. The feature comparisons
show how each feature value sits against the typical training range; they
are descriptive, not a formal explanation of the model's decision.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

import joblib
import numpy as np

from . import features as F

ARTIFACTS = Path(__file__).resolve().parent.parent / "artifacts"


@lru_cache(maxsize=1)
def load() -> tuple[Any, dict[str, Any]]:
    model = joblib.load(ARTIFACTS / "model.joblib")
    meta = json.loads((ARTIFACTS / "metadata.json").read_text())
    unknown = set(meta["feature_names"]) - set(F.FEATURE_NAMES)
    if unknown:
        raise RuntimeError(f"Saved model uses unknown features {unknown}. Run `python -m app.train`.")
    return model, meta


@lru_cache(maxsize=1)
def evaluation() -> dict[str, Any]:
    return json.loads((ARTIFACTS / "evaluation.json").read_text())


def compare(feats: dict[str, float]) -> list[dict[str, Any]]:
    _, meta = load()
    out = []
    for name in meta["feature_names"]:
        ref = meta["reference_ranges"][name]
        value = feats[name]
        if value > ref["p95"]:
            position = "above typical"
        elif value < ref["p5"]:
            position = "below typical"
        else:
            position = "typical"
        out.append({"feature": name, "value": round(value, 3), "typical_low": round(ref["p5"], 3),
                    "typical_median": round(ref["median"], 3), "typical_high": round(ref["p95"], 3),
                    "position": position, "description": meta["feature_descriptions"][name]})
    return out


def score_events(events: list[dict[str, Any]], actor: str) -> dict[str, Any]:
    model, meta = load()
    ok, reason = F.is_scoreable(events)
    if not ok:
        return {"status": "insufficient_activity", "reason": reason, "threshold": meta["threshold"],
                "n_events": len(events)}
    feats = F.extract_features(events, actor)
    score = float(-model.score_samples(np.array([F.to_row(feats, meta["feature_names"])]))[0])
    return {
        "status": "scored",
        "score": round(score, 4),
        "threshold": meta["threshold"],
        "alert": score >= meta["threshold"],
        "n_events": len(events),
        "features": feats,
        "feature_comparisons": compare(feats),
    }
