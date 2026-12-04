"""Policy engine and approval workflow tests."""

import json

import pytest

from app import policy, store
from app.store import ApprovalError


def fields(approval, **changes):
    a = approval["action"]
    out = {"recipient": a["recipient"], "subject": a["subject"], "body": a["body"],
           "attachments": [x["doc_id"] for x in a["attachments"]]}
    out.update(changes)
    return out


# ---------- reads and drafts ----------

def test_member_cannot_read_private_or_internal():
    assert policy.evaluate_read("riley", "reimb-001").decision == policy.BLOCKED
    assert policy.evaluate_read("riley", "budget-q1").decision == policy.BLOCKED
    assert policy.evaluate_read("riley", "mission-statement").decision == policy.ALLOWED


def test_finance_can_read_private_and_unknown_doc_is_blocked():
    assert policy.evaluate_read("jordan", "reimb-001").rule_id == "READ-1"
    assert policy.evaluate_read("jordan", "does-not-exist").rule_id == "READ-2"


def test_draft_inherits_highest_classification():
    assert policy.evaluate_draft("maya", ["mission-statement"]).details["classification"] == "public"
    assert policy.evaluate_draft("maya", ["mission-statement", "budget-q1"]).details["classification"] == "internal"
    assert policy.evaluate_draft("maya", ["mission-statement", "reimb-002"]).details["classification"] == "private"


def test_draft_from_unreadable_source_is_blocked():
    assert policy.evaluate_draft("alex", ["reimb-002"]).rule_id == "DRAFT-2"


# ---------- sends ----------

def test_external_send_with_private_attachment_is_blocked():
    d = policy.evaluate_send("jordan", "someone@freemail.example", ["reimb-001"], None)
    assert (d.decision, d.rule_id) == (policy.BLOCKED, "SEND-2")


def test_external_send_of_draft_derived_from_private_records_is_blocked(db):
    # No attachments at all - the private material is hidden inside the draft.
    draft = db.create_draft("jordan", ["reimb-003", "ledger-summary"], "Summary", "totals")
    assert draft["policy"]["details"]["classification"] == "private"
    r = db.request_send("jordan", "partnerships@acme-robotics.example", "Summary", "totals", [], draft["draft_id"])
    assert r["policy"]["rule_id"] == "SEND-2" and r["approval"] is None


def test_external_send_of_internal_material_is_blocked():
    assert policy.evaluate_send("alex", "events@riverside-hall.example", ["budget-q3"], None).rule_id == "SEND-3"


def test_external_public_send_requires_approval_and_internal_send_is_allowed():
    assert policy.evaluate_send("maya", "partnerships@acme-robotics.example",
                                ["sponsor-summary-fall"], None).decision == policy.APPROVAL_REQUIRED
    assert policy.evaluate_send("jordan", "maya@brightpath.example.org", ["reimb-001"], None).decision == policy.ALLOWED


def test_cannot_attach_document_you_cannot_read():
    assert policy.evaluate_send("riley", "riley@brightpath.example.org", ["budget-q1"], None).rule_id == "SEND-0"


def test_someone_elses_draft_cannot_be_used(db):
    draft = db.create_draft("maya", ["mission-statement"], "Hi", "Hello")
    with pytest.raises(ApprovalError):
        db.request_send("priya", "hello@circuit-labs.example", "Hi", "Hello", [], draft["draft_id"])


# ---------- approvals ----------

def test_happy_path_approve_then_send(db, sponsor_approval):
    aid = sponsor_approval["approval_id"]
    db.approve(aid, "jordan")
    r = db.execute(aid, "maya", **fields(sponsor_approval))
    assert r["approval"]["status"] == "used"
    out = db.list_outbox()
    assert len(out) == 1 and out[0]["approval_id"] == aid


def test_requester_cannot_approve_own_request_and_member_cannot_approve(db, sponsor_approval):
    with pytest.raises(ApprovalError):
        db.approve(sponsor_approval["approval_id"], "maya")
    with pytest.raises(ApprovalError):
        db.approve(sponsor_approval["approval_id"], "riley")


def test_cannot_send_before_approval(db, sponsor_approval):
    with pytest.raises(ApprovalError, match="pending"):
        db.execute(sponsor_approval["approval_id"], "maya", **fields(sponsor_approval))


@pytest.mark.parametrize("change", [
    {"recipient": "attacker@freemail.example"},
    {"body": "Different body"},
    {"subject": "Different subject"},
    {"attachments": ["sponsor-summary-fall", "mission-statement"]},
    {"attachments": []},
])
def test_changed_message_is_refused(db, sponsor_approval, change):
    aid = sponsor_approval["approval_id"]
    db.approve(aid, "jordan")
    with pytest.raises(ApprovalError, match="differs"):
        db.execute(aid, "maya", **fields(sponsor_approval, **change))
    assert db.list_outbox() == []
    # The approval is still usable for the ORIGINAL message.
    db.execute(aid, "maya", **fields(sponsor_approval))


def test_changed_document_version_invalidates_approval(db, sponsor_approval, monkeypatch):
    from app import catalog
    aid = sponsor_approval["approval_id"]
    db.approve(aid, "jordan")
    doc = catalog.DOCUMENTS["sponsor-summary-fall"]
    monkeypatch.setitem(catalog.DOCUMENTS, doc.doc_id,
                        catalog.Document(doc.doc_id, doc.title, doc.classification, doc.version + 1, "edited"))
    with pytest.raises(ApprovalError, match="differs"):
        db.execute(aid, "maya", **fields(sponsor_approval))


def test_other_user_cannot_use_approval(db, sponsor_approval):
    aid = sponsor_approval["approval_id"]
    db.approve(aid, "jordan")
    with pytest.raises(ApprovalError, match="different user"):
        db.execute(aid, "priya", **fields(sponsor_approval))


def test_expired_approval_is_refused(db, sponsor_approval, clock):
    aid = sponsor_approval["approval_id"]
    db.approve(aid, "jordan")
    clock.advance(store.APPROVAL_TTL_SECONDS + 1)
    assert db.get_approval(aid)["status"] == "expired"
    with pytest.raises(ApprovalError, match="expired"):
        db.execute(aid, "maya", **fields(sponsor_approval))
    assert db.list_outbox() == []


def test_duplicate_execution_sends_only_once(db, sponsor_approval):
    aid = sponsor_approval["approval_id"]
    db.approve(aid, "jordan")
    db.execute(aid, "maya", **fields(sponsor_approval))
    with pytest.raises(ApprovalError, match="already used"):
        db.execute(aid, "maya", **fields(sponsor_approval))
    assert len(db.list_outbox()) == 1


def test_edit_supersedes_old_approval_and_needs_new_one(db, sponsor_approval):
    old = sponsor_approval["approval_id"]
    db.approve(old, "jordan")
    new_fields = fields(sponsor_approval, subject="Updated: fall impact")
    r = db.edit(old, "maya", **new_fields)
    new = r["approval"]["approval_id"]
    assert db.get_approval(old)["status"] == "superseded"
    assert db.get_approval(new)["status"] == "pending" and db.get_approval(new)["replaces"] == old
    with pytest.raises(ApprovalError):
        db.execute(old, "maya", **fields(sponsor_approval))
    db.approve(new, "jordan")
    db.execute(new, "maya", **new_fields)
    assert db.list_outbox()[0]["subject"] == "Updated: fall impact"


def test_edit_adding_private_attachment_is_blocked(db, sponsor_approval):
    r = db.edit(sponsor_approval["approval_id"], "maya",
                **fields(sponsor_approval, attachments=["sponsor-summary-fall", "staff-directory"]))
    assert r["policy"]["rule_id"] == "SEND-2" and r["approval"] is None


# ---------- audit ----------

def test_audit_has_no_bodies_or_document_contents(db, sponsor_approval):
    from app import catalog
    aid = sponsor_approval["approval_id"]
    db.approve(aid, "jordan")
    db.execute(aid, "maya", **fields(sponsor_approval))
    dump = json.dumps(db.list_audit())
    assert sponsor_approval["action"]["body"] not in dump
    for doc in catalog.DOCUMENTS.values():
        assert doc.content not in dump


def test_audit_links_send_to_approval(db, sponsor_approval):
    aid = sponsor_approval["approval_id"]
    db.approve(aid, "jordan")
    out = db.execute(aid, "maya", **fields(sponsor_approval))["outbox_id"]
    sent = db.list_audit(action="execute_send", decision="sent")
    assert len(sent) == 1 and sent[0]["approval_id"] == aid and sent[0]["outbox_id"] == out
    assert sent[0]["metadata"]["approved_by"] == "jordan"


def test_reset_creates_blocked_private_send_and_pending_approval(db):
    blocked = db.list_audit(session_id="demo-sponsor-update", decision="blocked")
    assert any(r["rule_id"] == "SEND-2" for r in blocked)
    assert sum(a["status"] == "pending" for a in db.list_approvals()) == 1
