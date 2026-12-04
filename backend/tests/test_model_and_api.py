"""Feature consistency, model behaviour and API tests."""

import json

import numpy as np

from app import features as F
from app import model
from app.demo import DEMO_SESSIONS
from app.generator import generate
from app.train import ARTIFACTS, anomaly_scores


def test_generator_is_reproducible():
    a, b = generate(), generate()
    assert json.dumps(a) == json.dumps(b)


def test_feature_extractor_ignores_labels_and_scenario():
    s = generate()[0]
    with_meta = F.extract_features(s["events"], s["actor"])
    stripped = [{k: v for k, v in e.items()} for e in s["events"]]
    assert with_meta == F.extract_features(stripped, s["actor"])
    # The extractor signature only accepts events and actor - no label can be passed in.
    assert list(F.extract_features.__code__.co_varnames[:2]) == ["events", "actor"]


def test_training_and_live_scoring_agree():
    """The live /score path and the offline training path must produce identical scores."""
    m, meta = model.load()
    sessions = [s for s in generate() if F.is_scoreable(s["events"])[0]][:50]
    offline = anomaly_scores(m, np.array([F.to_row(F.extract_features(s["events"], s["actor"]))
                                          for s in sessions]))
    live = [model.score_events(s["events"], s["actor"])["score"] for s in sessions]
    assert np.allclose(offline, live, atol=1e-4)


def test_saved_metadata_matches_code():
    meta = json.loads((ARTIFACTS / "metadata.json").read_text())
    assert meta["feature_names"] == F.FEATURE_NAMES


def test_short_session_is_insufficient():
    s = DEMO_SESSIONS["demo-rapid-private-send"]
    assert model.score_events(s["events"][:3], s["actor"])["status"] == "insufficient_activity"


def test_demo_sessions_both_open_eight_docs_but_score_differently():
    a, b = DEMO_SESSIONS["demo-routine-budget"], DEMO_SESSIONS["demo-rapid-private-send"]
    fa, fb = (F.extract_features(s["events"], s["actor"]) for s in (a, b))
    assert fa["distinct_docs_read"] == fb["distinct_docs_read"] == 8
    sa, sb = model.score_events(a["events"], a["actor"]), model.score_events(b["events"], b["actor"])
    assert not sa["alert"] and sb["alert"]


def test_replay_uses_only_revealed_events(client):
    sid = "demo-rapid-private-send"
    r = client.get(f"/api/sessions/{sid}/replay", params={"upto": 5}).json()
    s = DEMO_SESSIONS[sid]
    assert r["revealed"] == 5 and not r["complete"] and "final" not in r
    assert r["model"]["score"] == model.score_events(s["events"][:5], s["actor"])["score"]
    full = client.get(f"/api/sessions/{sid}/replay", params={"upto": 999}).json()
    assert full["complete"] and full["final"]["policy_counts"]["blocked"] == 1


def test_model_alert_and_policy_are_independent(client):
    """Routine-looking session still has a blocked action; the alerting session still has allowed reads."""
    a = client.get("/api/sessions/demo-routine-budget/replay", params={"upto": 999}).json()
    b = client.get("/api/sessions/demo-rapid-private-send/replay", params={"upto": 999}).json()
    assert not a["model"]["alert"] and a["final"]["policy_counts"]["blocked"] >= 1
    assert b["model"]["alert"] and b["final"]["policy_counts"]["allowed"] >= 8


def test_score_endpoint_validates_input(client):
    assert client.post("/api/score", json={"actor": "nobody", "events": []}).status_code == 422
    bad = {"actor": "maya", "events": [{"t": 0, "actor": "maya", "action": "request_send",
                                         "params": {"recipient": "not-an-email"}}]}
    assert client.post("/api/score", json=bad).status_code == 422
    ok = {"actor": "jordan", "events": DEMO_SESSIONS["demo-rapid-private-send"]["events"]}
    assert client.post("/api/score", json=ok).json()["alert"] is True


def test_api_approval_flow_and_reuse_returns_409(client):
    pending = next(a for a in client.get("/api/approvals").json() if a["status"] == "pending")
    aid, act = pending["approval_id"], pending["action"]
    body = {"recipient": act["recipient"], "subject": act["subject"], "body": act["body"],
            "attachments": [x["doc_id"] for x in act["attachments"]]}
    assert client.post(f"/api/approvals/{aid}/approve", json={"approver": "jordan"}).status_code == 200
    assert client.post(f"/api/approvals/{aid}/execute", json={**body, "requester": "maya"}).status_code == 200
    assert client.post(f"/api/approvals/{aid}/execute", json={**body, "requester": "maya"}).status_code == 409


def test_evaluation_endpoint_is_labelled_simulated(client):
    ev = client.get("/api/evaluation").json()
    assert ev["simulated"] is True
    assert set(ev["test_metrics"]) == {"isolation_forest", "isolation_forest_v1", "model_or_rule",
                                       "doc_count_rule", "private_first_time_rule"}


def test_held_out_variants_only_appear_in_test_split():
    from app.generator import HELD_OUT_VARIANTS
    from app.train import split_groups
    sessions = generate()
    assignment = split_groups(sessions)
    for s in sessions:
        if s["scenario"] in HELD_OUT_VARIANTS:
            assert assignment[s["group_id"]] == "test"
        if s["label"] == 1:
            assert assignment[s["group_id"]] != "train"  # suspicious sessions are never trained on


def test_cert_split_keeps_insiders_out_of_training_and_users_whole():
    from app.cert import split_users
    users = [f"U{i:04d}" for i in range(200)]
    insiders = set(users[:14])
    a = split_users(users, insiders)
    assert all(a[u] != "train" for u in insiders)
    assert set(a) == set(users)  # every user in exactly one split
    assert {a[u] for u in insiders} == {"val", "test"}


def test_cert_endpoint_reports_availability(client):
    r = client.get("/api/evaluation/cert").json()
    assert "available" in r
    if r["available"]:
        assert "Lindauer" in r["citation"] and r["test_metrics"]["isolation_forest"]["n"] > 0
