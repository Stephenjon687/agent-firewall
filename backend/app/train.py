"""Train and evaluate the anomaly model. Run:  python -m app.train

Steps
  1. Generate the seeded synthetic dataset (SIMULATED).
  2. Compute features with the shared extractor; set aside sessions too
     short to score.
  3. Split BY GROUP (near-duplicates stay together):
       routine groups     -> 60% train / 20% validation / 20% test
       suspicious groups  -> 50% validation / 50% test   (never trained on)
       held-out variants  -> test only (unseen patterns)
  4. Fit Isolation Forest on routine TRAIN sessions only.
  5. Pick the alert threshold on VALIDATION: the most sensitive threshold
     that keeps the false-positive rate at or below 5%.
  6. Report final numbers on the untouched TEST set, next to two rule
     baselines.
  7. Save model, threshold, feature definitions, reference ranges and
     evaluation results to backend/artifacts/.
"""

from __future__ import annotations

import json
import random
from collections import defaultdict
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import IsolationForest

from . import features as F
from .generator import HELD_OUT_VARIANTS, SEED, generate

ARTIFACTS = Path(__file__).resolve().parent.parent / "artifacts"
MAX_VAL_FPR = 0.05


# ---------- baselines (fixed in advance, not tuned on test) ----------

def rule_doc_count(f: dict[str, float]) -> bool:
    """Simple rule: flag any session that opens 8 or more different documents."""
    return f["distinct_docs_read"] >= 8


def rule_private_first_time(f: dict[str, float]) -> bool:
    """Stronger rule: a burst of 3+ private reads AND an email to a first-time external recipient."""
    return f["max_private_reads_5min"] >= 3 and f["first_time_recipient_count"] >= 1


BASELINES = {
    "doc_count_rule": ("Document-count rule (8+ documents opened)", rule_doc_count),
    "private_first_time_rule": ("Private-read + first-time-recipient rule", rule_private_first_time),
}


def anomaly_scores(model: IsolationForest, X: np.ndarray) -> np.ndarray:
    """Higher = more unusual. (sklearn's score_samples is the opposite sign.)"""
    return -model.score_samples(X)


def metrics(y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, Any]:
    tp = int(((y_pred == 1) & (y_true == 1)).sum())
    fp = int(((y_pred == 1) & (y_true == 0)).sum())
    tn = int(((y_pred == 0) & (y_true == 0)).sum())
    fn = int(((y_pred == 0) & (y_true == 1)).sum())
    return {
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
        "false_positive_rate": fp / (fp + tn) if fp + tn else None,
        "tp": tp, "fp": fp, "tn": tn, "fn": fn,
        "n": int(len(y_true)), "n_suspicious": int(y_true.sum()), "n_routine": int((y_true == 0).sum()),
    }


def split_groups(sessions: list[dict[str, Any]]) -> dict[str, str]:
    """Assign each group_id to train / val / test, stratified by scenario."""
    rng = random.Random(SEED)
    by_scenario: dict[str, list[str]] = defaultdict(list)
    label_of: dict[str, int] = {}
    for s in sessions:
        if s["group_id"] not in label_of:
            by_scenario[s["scenario"]].append(s["group_id"])
            label_of[s["group_id"]] = s["label"]
    assignment: dict[str, str] = {}
    for scenario, groups in by_scenario.items():
        groups = sorted(groups)
        rng.shuffle(groups)
        n = len(groups)
        # Each part is (split name, index where that split ENDS).
        if scenario in HELD_OUT_VARIANTS:
            parts = [("test", n)]
        elif label_of[groups[0]] == 0:
            parts = [("train", round(n * 0.6)), ("val", round(n * 0.8)), ("test", n)]
        else:
            parts = [("val", round(n * 0.5)), ("test", n)]
        start = 0
        for split, end in parts:
            for g in groups[start:end]:
                assignment[g] = split
            start = end
    return assignment


def build_frame(sessions: list[dict[str, Any]]) -> tuple[pd.DataFrame, int]:
    rows, skipped = [], 0
    for s in sessions:
        ok, _ = F.is_scoreable(s["events"])
        if not ok:
            skipped += 1
            continue
        feats = F.extract_features(s["events"], s["actor"])  # events + actor only
        rows.append({"session_id": s["session_id"], "group_id": s["group_id"], "scenario": s["scenario"],
                     "label": s["label"], "held_out_variant": s["held_out_variant"],
                     "n_events": len(s["events"]), **feats})
    return pd.DataFrame(rows), skipped


def choose_threshold(val_scores: np.ndarray, val_y: np.ndarray) -> float:
    """Lowest threshold (most alerts) whose validation FPR stays <= MAX_VAL_FPR."""
    best = float(val_scores.max()) + 1e-9
    for th in sorted(set(val_scores.round(6)), reverse=True):
        pred = (val_scores >= th).astype(int)
        fpr = metrics(val_y, pred)["false_positive_rate"]
        if fpr is not None and fpr <= MAX_VAL_FPR:
            best = float(th)
        else:
            break
    return best


def fit_model(train: pd.DataFrame, val: pd.DataFrame, names: list[str]) -> tuple[IsolationForest, float]:
    """Fit on routine training sessions only; choose the threshold on validation."""
    model = IsolationForest(n_estimators=300, max_samples="auto", contamination="auto", random_state=SEED)
    model.fit(train[names].to_numpy())
    val_scores = anomaly_scores(model, val[names].to_numpy())
    return model, choose_threshold(val_scores, val.label.to_numpy())


def main() -> None:
    sessions = generate()
    df, skipped = build_frame(sessions)
    assignment = split_groups(sessions)
    df["split"] = df["group_id"].map(assignment)

    train = df[(df.split == "train") & (df.label == 0)]
    val = df[df.split == "val"]
    test = df[df.split == "test"].copy()
    assert not (set(train.group_id) & set(test.group_id)), "group leakage"
    y = test.label.to_numpy()

    # v1 (original 8 speed-heavy features) and v2 (+3 speed-independent features) are
    # trained on IDENTICAL splits so the before/after comparison is fair. v2 is shipped.
    model_v1, threshold_v1 = fit_model(train, val, F.FEATURE_NAMES_V1)
    model, threshold = fit_model(train, val, F.FEATURE_NAMES)
    test["score_v1"] = anomaly_scores(model_v1, test[F.FEATURE_NAMES_V1].to_numpy())
    test["score"] = anomaly_scores(model, test[F.FEATURE_NAMES].to_numpy())

    flags = {
        "isolation_forest": (test.score >= threshold).astype(int),
        "isolation_forest_v1": (test.score_v1 >= threshold_v1).astype(int),
    }
    records = test[F.FEATURE_NAMES].to_dict("records")
    for key, (_, rule) in BASELINES.items():
        flags[key] = pd.Series([int(rule(r)) for r in records], index=test.index)
    # Layered defense: alert if the model OR the precise rule fires.
    flags["model_or_rule"] = (flags["isolation_forest"] | flags["private_first_time_rule"]).astype(int)

    names = {
        "isolation_forest": "Isolation Forest v2 (shipped, 11 features)",
        "isolation_forest_v1": "Isolation Forest v1 (original 8 features)",
        "model_or_rule": "Model v2 OR private+first-time rule",
        **{k: n for k, (n, _) in BASELINES.items()},
    }
    for key, f in flags.items():
        test[key] = f
    results = {key: {"name": names[key], **metrics(y, flags[key].to_numpy())} for key in names}

    # Seen vs held-out (new) patterns, per method.
    by_variant = []
    for scenario, grp in test.groupby("scenario"):
        row = {"scenario": scenario, "label": "suspicious" if grp.label.iloc[0] else "routine",
               "held_out": bool(grp.held_out_variant.iloc[0]), "n": int(len(grp))}
        for key in names:
            row[key] = float(grp[key].mean())
        by_variant.append(row)

    def examples(mask: pd.Series) -> list[dict[str, Any]]:
        rows = test[mask].sort_values("score", ascending=False).head(8)
        return [{"session_id": r["session_id"], "scenario": r["scenario"], "score": round(float(r["score"]), 3),
                 "n_events": int(r["n_events"]),
                 "features": {k: round(float(r[k]), 3) for k in F.FEATURE_NAMES}}
                for r in rows.to_dict("records")]

    ref = {}
    for name in F.FEATURE_NAMES:
        col = train[name]
        ref[name] = {"p5": float(col.quantile(0.05)), "median": float(col.median()),
                     "p95": float(col.quantile(0.95))}

    split_counts = {split: {"routine": int(((df.split == split) & (df.label == 0)).sum()),
                            "suspicious": int(((df.split == split) & (df.label == 1)).sum())}
                    for split in ["train", "val", "test"]}
    split_counts["train"]["suspicious"] = 0  # suspicious sessions are never trained on

    model_flag = test["isolation_forest"]
    evaluation = {
        "simulated": True,
        "note": "All data is synthetic and generated with a fixed seed. Metrics describe this simulation, "
                "not real-world performance.",
        "dataset": {"sessions_generated": len(sessions), "too_short_to_score": skipped,
                    "scored_sessions": int(len(df)), "splits": split_counts,
                    "held_out_variants": sorted(HELD_OUT_VARIANTS),
                    "test_suspicious_share": float(y.mean())},
        "threshold": threshold,
        "threshold_v1": threshold_v1,
        "threshold_rule": f"Lowest score threshold with validation false-positive rate <= {MAX_VAL_FPR:.0%}",
        "feature_names_v1": F.FEATURE_NAMES_V1,
        "feature_names_v2": F.FEATURE_NAMES,
        "test_metrics": results,
        "by_variant": by_variant,
        "false_positive_examples": examples((model_flag == 1) & (test.label == 0)),
        "missed_detection_examples": examples((model_flag == 0) & (test.label == 1)),
    }
    metadata = {
        "feature_names": F.FEATURE_NAMES,
        "feature_descriptions": F.FEATURE_DESCRIPTIONS,
        "threshold": threshold,
        "reference_ranges": ref,
        "training_sessions": int(len(train)),
        "seed": SEED,
        "sklearn_version": sklearn.__version__,
        "min_events_to_score": F.MIN_EVENTS_TO_SCORE,
    }

    ARTIFACTS.mkdir(exist_ok=True)
    joblib.dump(model, ARTIFACTS / "model.joblib")
    (ARTIFACTS / "metadata.json").write_text(json.dumps(metadata, indent=2))
    (ARTIFACTS / "evaluation.json").write_text(json.dumps(evaluation, indent=2))

    print(f"sessions={len(sessions)} too_short={skipped} train={len(train)} val={len(val)} test={len(test)}")
    print(f"threshold v2={threshold:.3f} v1={threshold_v1:.3f}")
    for key, r in results.items():
        p = "n/a" if r["precision"] is None else f"{r['precision']:.3f}"
        print(f"{key:26s} precision={p} recall={r['recall']:.3f} fpr={r['false_positive_rate']:.3f} "
              f"tp={r['tp']} fp={r['fp']} tn={r['tn']} fn={r['fn']}")
    for row in by_variant:
        print(f"  {row['scenario']:22s} held_out={row['held_out']!s:5s} n={row['n']:3d} "
              f"v1={row['isolation_forest_v1']:.2f} v2={row['isolation_forest']:.2f} combo={row['model_or_rule']:.2f}")


if __name__ == "__main__":
    main()
