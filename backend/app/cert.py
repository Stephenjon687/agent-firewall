"""Benchmark on the CMU CERT Insider Threat Test Dataset, release r4.2.

    Lindauer, Brian (2020). Insider Threat Test Dataset. Carnegie Mellon University.
    Dataset. https://doi.org/10.1184/R1/12841247.v1   (license: CC BY 4.0)

CERT is NOT AI-assistant data: it is a (synthetic, research-standard) record of
~1,000 employees' logons, USB use, file copies and emails over about 17 months,
with 70 labelled insiders. We use it to test whether the SAME METHOD -
behavioral features + Isolation Forest trained only on normal behavior +
threshold chosen on validation + group split + rule baselines - holds up on
data we did not design.

Unit of analysis: one user-day (like one "session"). A user-day is labelled
malicious if the answer key lists any malicious event for that user on that day.

Run (after downloading r4.2 + answers into data/cert/ and extracting):
    python -m app.cert
Only aggregate metrics are written to artifacts/cert_evaluation.json; no raw
CERT records are copied into the repo.
"""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from .train import ARTIFACTS, anomaly_scores, metrics

ROOT = Path(__file__).resolve().parents[2] / "data" / "cert"
RELEASE = "r4.2"
SEED = 20261208
COMPANY_DOMAIN = "dtaa.com"
WORK_START, WORK_END = 7, 19  # "after hours" = before 7:00 or from 19:00
MAX_VAL_FPR = 0.01  # insider days are rare, so we allow far fewer false alarms than on the simulated data
CITATION = ("Lindauer, Brian (2020). Insider Threat Test Dataset. Carnegie Mellon University. "
            "Dataset. https://doi.org/10.1184/R1/12841247.v1 (CC BY 4.0)")

# The ONE CERT feature definition, used for training, validation and test alike.
CERT_FEATURES = [
    "logons", "after_hours_logons", "distinct_pcs",
    "usb_connects", "after_hours_usb",
    "files_copied", "after_hours_files",
    "emails_sent", "external_emails", "external_emails_with_attachments",
    "weekend",
    # Per-user context: how today compares with this user's own typical day
    # (computed from that user's history; no labels involved).
    "usb_vs_own_median", "files_vs_own_median",
]

CERT_FEATURE_DESCRIPTIONS = {
    "logons": "Logon events that day.",
    "after_hours_logons": "Logons before 7:00 or after 19:00.",
    "distinct_pcs": "Different computers used.",
    "usb_connects": "Removable-drive connections.",
    "after_hours_usb": "Removable-drive connections outside 7:00-19:00.",
    "files_copied": "Files copied to removable media.",
    "after_hours_files": "Files copied outside 7:00-19:00.",
    "emails_sent": "Emails sent.",
    "external_emails": "Emails with at least one recipient outside the company.",
    "external_emails_with_attachments": "External emails that carried attachments.",
    "weekend": "1 if Saturday or Sunday.",
    "usb_vs_own_median": "USB connections minus this user's own median day.",
    "files_vs_own_median": "Files copied minus this user's own median day.",
}


def _read(name: str, usecols: list[str]) -> pd.DataFrame:
    path = ROOT / RELEASE / name
    chunks = []
    for chunk in pd.read_csv(path, usecols=usecols, chunksize=500_000, dtype=str):
        chunk["date"] = pd.to_datetime(chunk["date"], format="%m/%d/%Y %H:%M:%S")
        chunks.append(chunk)
    df = pd.concat(chunks, ignore_index=True)
    df["day"] = df["date"].dt.normalize()
    df["after_hours"] = (df["date"].dt.hour < WORK_START) | (df["date"].dt.hour >= WORK_END)
    return df


def build_daily_features() -> pd.DataFrame:
    """Aggregate raw CERT logs into one row of features per (user, day)."""
    logon = _read("logon.csv", ["date", "user", "pc", "activity"])
    logon = logon[logon["activity"] == "Logon"]
    device = _read("device.csv", ["date", "user", "pc", "activity"])
    device = device[device["activity"] == "Connect"]
    files = _read("file.csv", ["date", "user", "pc"])
    email = _read("email.csv", ["date", "user", "to", "cc", "bcc", "attachments"])

    def external(row_to: pd.Series, row_cc: pd.Series, row_bcc: pd.Series) -> pd.Series:
        allr = (row_to.fillna("") + ";" + row_cc.fillna("") + ";" + row_bcc.fillna("")).str.lower()
        return allr.str.split(";").apply(lambda xs: any(x and not x.endswith("@" + COMPANY_DOMAIN) for x in xs))

    email["external"] = external(email["to"], email["cc"], email["bcc"])
    has_att = pd.to_numeric(email["attachments"], errors="coerce").fillna(0) > 0
    email["ext_att"] = email["external"] & has_att

    key = ["user", "day"]
    parts = [
        logon.groupby(key).agg(logons=("pc", "size"), after_hours_logons=("after_hours", "sum"),
                               distinct_pcs=("pc", "nunique")),
        device.groupby(key).agg(usb_connects=("pc", "size"), after_hours_usb=("after_hours", "sum")),
        files.groupby(key).agg(files_copied=("pc", "size"), after_hours_files=("after_hours", "sum")),
        email.groupby(key).agg(emails_sent=("external", "size"), external_emails=("external", "sum"),
                               external_emails_with_attachments=("ext_att", "sum")),
    ]
    daily = pd.concat(parts, axis=1).fillna(0).reset_index()
    daily["weekend"] = (daily["day"].dt.dayofweek >= 5).astype(int)
    for col, own in (("usb_connects", "usb_vs_own_median"), ("files_copied", "files_vs_own_median")):
        daily[own] = daily[col] - daily.groupby("user")[col].transform("median")
    return daily


def load_labels() -> tuple[set[tuple[str, pd.Timestamp]], dict[str, int]]:
    """Malicious (user, day) pairs and each insider's scenario number, from the answer key."""
    answers = ROOT / "answers_x" / "answers"
    insiders = pd.read_csv(answers / "insiders.csv", dtype=str)
    insiders = insiders[insiders["dataset"] == RELEASE.lstrip("r")]
    bad: set[tuple[str, pd.Timestamp]] = set()
    scenario: dict[str, int] = {}
    for row in insiders.itertuples():
        scenario[row.user] = int(row.scenario)
        path = answers / f"{RELEASE}-{row.scenario}" / row.details
        for line in path.read_text().splitlines():
            parts = line.split(",")
            if len(parts) > 3:
                ts = pd.to_datetime(parts[2], format="%m/%d/%Y %H:%M:%S")
                bad.add((parts[3], ts.normalize()))
    return bad, scenario


def split_users(users: list[str], insiders: set[str]) -> dict[str, str]:
    """Group split BY USER: all of a person's days stay in one split."""
    rng = random.Random(SEED)
    normal = sorted(u for u in users if u not in insiders)
    bad = sorted(insiders)
    rng.shuffle(normal)
    rng.shuffle(bad)
    out: dict[str, str] = {}
    n = len(normal)
    for i, u in enumerate(normal):
        out[u] = "train" if i < n * 0.6 else "val" if i < n * 0.8 else "test"
    for i, u in enumerate(bad):
        out[u] = "val" if i < len(bad) / 2 else "test"  # insiders never in training
    return out


RULES = {
    "after_hours_usb_rule": ("After-hours USB rule (any USB use outside 7:00-19:00)",
                             lambda r: r["after_hours_usb"] >= 1),
    "volume_rule": ("Volume rule (10+ files copied to removable media)",
                    lambda r: r["files_copied"] >= 10),
}


def main() -> None:
    if not (ROOT / RELEASE / "logon.csv").exists():
        sys.exit(f"CERT {RELEASE} not found under {ROOT}. See README (CERT benchmark) for download steps.")
    daily = build_daily_features()
    bad, scenario = load_labels()
    daily["label"] = [int((u, d) in bad) for u, d in zip(daily["user"], daily["day"])]
    insiders = set(scenario)
    assignment = split_users(sorted(daily["user"].unique()), insiders)
    daily["split"] = daily["user"].map(assignment)

    train = daily[daily.split == "train"]
    val = daily[daily.split == "val"]
    test = daily[daily.split == "test"].copy()
    assert train.label.sum() == 0 and not (set(train.user) & set(test.user))

    model = IsolationForest(n_estimators=300, max_samples=4096, random_state=SEED)
    model.fit(train[CERT_FEATURES].to_numpy(dtype=float))

    val_scores = anomaly_scores(model, val[CERT_FEATURES].to_numpy(dtype=float))
    order = np.sort(val_scores[val.label.to_numpy() == 0])
    threshold = float(order[int(np.ceil(len(order) * (1 - MAX_VAL_FPR))) - 1])  # top 1% of normal val days

    test["score"] = anomaly_scores(model, test[CERT_FEATURES].to_numpy(dtype=float))
    flags = {"isolation_forest": (test.score > threshold).astype(int)}
    for key, (_, rule) in RULES.items():
        flags[key] = test.apply(lambda r: int(rule(r)), axis=1)
    flags["model_or_rule"] = (flags["isolation_forest"] | flags["after_hours_usb_rule"]).astype(int)
    names = {"isolation_forest": "Isolation Forest (same method as the demo model)",
             "model_or_rule": "Model OR after-hours USB rule",
             **{k: n for k, (n, _) in RULES.items()}}
    y = test.label.to_numpy()
    results = {}
    for key, f in flags.items():
        test[key] = f
        m = metrics(y, f.to_numpy())
        # Insider-level view: was each test insider flagged on at least one malicious day?
        bad_days = test[(test.label == 1)]
        caught_users = bad_days[bad_days[key] == 1]["user"].nunique()
        m["insiders_caught"] = int(caught_users)
        m["insiders_total"] = int(bad_days["user"].nunique())
        m["alerts_per_1000_user_days"] = float(f.mean() * 1000)
        results[key] = {"name": names[key], **m}

    by_scenario = []
    for sc in sorted(set(scenario.values())):
        users = {u for u, s in scenario.items() if s == sc and assignment.get(u) == "test"}
        days = test[test.user.isin(users) & (test.label == 1)]
        row = {"scenario": sc, "insiders": len(users), "malicious_days": int(len(days))}
        for key in names:
            row[key] = float(days[key].mean()) if len(days) else None
        by_scenario.append(row)

    ref = {c: {"p5": float(train[c].quantile(0.05)), "median": float(train[c].median()),
               "p95": float(train[c].quantile(0.95))} for c in CERT_FEATURES}
    out = {
        "source": "CMU CERT Insider Threat Test Dataset, release r4.2",
        "citation": CITATION,
        "simulated": True,
        "note": "CERT is a synthetic research benchmark of employee activity (not AI-assistant activity). "
                "It tests whether the method generalizes to data this project did not generate.",
        "unit": "user-day",
        "threshold": threshold,
        "threshold_rule": f"Score above the top {MAX_VAL_FPR:.0%} of normal validation user-days",
        "dataset": {
            "users": int(daily.user.nunique()), "insiders": len(insiders),
            "user_days": int(len(daily)), "malicious_user_days": int(daily.label.sum()),
            "splits": {s: {"users": int(daily[daily.split == s].user.nunique()),
                           "user_days": int((daily.split == s).sum()),
                           "malicious_user_days": int(daily[daily.split == s].label.sum())}
                       for s in ["train", "val", "test"]},
            "test_malicious_share": float(y.mean()),
            "not_used": "http.csv (web browsing) was not used, to keep processing light; "
                        "scenarios that rely on web activity are harder to detect without it.",
        },
        "features": CERT_FEATURES,
        "feature_descriptions": CERT_FEATURE_DESCRIPTIONS,
        "reference_ranges": ref,
        "test_metrics": results,
        "by_scenario": by_scenario,
    }
    ARTIFACTS.mkdir(exist_ok=True)
    (ARTIFACTS / "cert_evaluation.json").write_text(json.dumps(out, indent=2))
    print(json.dumps({k: {kk: v[kk] for kk in ("precision", "recall", "false_positive_rate", "tp", "fp", "fn",
                                               "insiders_caught", "insiders_total", "alerts_per_1000_user_days")}
                      for k, v in results.items()}, indent=1))
    print(json.dumps(by_scenario, indent=1))
    print(json.dumps(out["dataset"], indent=1, default=str))


if __name__ == "__main__":
    main()
