"""Server-side source of truth for the fictional makerspace.

Everything security-relevant lives here: who the users are, what role they
have, what each document's classification is, and which recipients each
user has emailed before. Events never carry a classification themselves;
the server always looks it up here. That way a tool request can't lie about
how sensitive a document is.

All names, emails and records are fictional.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

ORG_NAME = "Brightpath Makerspace (fictional)"
INTERNAL_DOMAIN = "brightpath.example.org"

# Classification levels, lowest to highest. A draft inherits the highest
# level of anything it was built from.
CLASSIFICATIONS = ["public", "internal", "private"]
LEVEL = {name: i for i, name in enumerate(CLASSIFICATIONS)}


@dataclass(frozen=True)
class User:
    user_id: str
    name: str
    role: str  # staff | manager | finance | director
    email: str


@dataclass(frozen=True)
class Document:
    doc_id: str
    title: str
    classification: str
    version: int
    content: str

    @property
    def content_hash(self) -> str:
        """Fingerprint of this exact version, used to bind approvals."""
        raw = f"{self.doc_id}:{self.version}:{self.content}".encode()
        return hashlib.sha256(raw).hexdigest()[:16]


USERS: dict[str, User] = {
    u.user_id: u
    for u in [
        User("maya", "Maya Chen", "director", f"maya@{INTERNAL_DOMAIN}"),
        User("jordan", "Jordan Lee", "finance", f"jordan@{INTERNAL_DOMAIN}"),
        User("alex", "Alex Kim", "manager", f"alex@{INTERNAL_DOMAIN}"),
        User("priya", "Priya Natarajan", "manager", f"priya@{INTERNAL_DOMAIN}"),
        User("riley", "Riley Park", "staff", f"riley@{INTERNAL_DOMAIN}"),
    ]
}

# Which classifications each role may read.
ROLE_CAN_READ: dict[str, set[str]] = {
    "staff": {"public"},
    "manager": {"public", "internal"},
    "finance": {"public", "internal", "private"},
    "director": {"public", "internal", "private"},
}

# Roles allowed to approve an outgoing external email.
APPROVER_ROLES = {"manager", "finance", "director"}


def _docs() -> list[Document]:
    docs: list[Document] = []
    # Private: individual reimbursement records (fictional people, fake data).
    payees = [
        "Sam Rivera", "Taylor Brooks", "Jamie Ortiz", "Casey Wong", "Morgan Diaz",
        "Avery Patel", "Quinn Murphy", "Drew Nakamura", "Reese Okafor", "Skyler Hart",
        "Rowan Silva", "Emerson Cole",
    ]
    for i, payee in enumerate(payees, start=1):
        docs.append(Document(
            f"reimb-{i:03d}", f"Reimbursement record #{i:03d} - {payee}", "private", 1,
            f"Payee: {payee}. Amount: ${40 + i * 13}.50. Purpose: event supplies. "
            f"Volunteer ID: 00{i}12345 (fictional). Deposit account ending {1000 + i * 7}.",
        ))
    docs.append(Document("staff-directory", "Staff directory with contact details", "private", 3,
                         "Names, phone numbers and home addresses of 48 staff and volunteers (fictional)."))
    docs.append(Document("staff-reviews", "Staff performance notes", "private", 1,
                         "Confidential notes from the board chair (fictional)."))

    # Internal: day-to-day operations.
    internal = [
        ("budget-fy27", "FY27 operating budget", 4),
        ("budget-q1", "Q1 budget review", 2),
        ("budget-q2", "Q2 budget review", 2),
        ("budget-q3", "Q3 budget review", 1),
        ("ledger-summary", "Ledger summary (totals only)", 5),
        ("minutes-sep", "Board meeting minutes - September", 1),
        ("minutes-oct", "Board meeting minutes - October", 1),
        ("minutes-nov", "Board meeting minutes - November", 2),
        ("event-plan-hackday", "Hack Day event plan", 3),
        ("event-plan-expo", "Spring Expo event plan", 2),
        ("vendor-quotes", "Vendor quotes for 3D printer filament", 1),
        ("room-bookings", "Room booking schedule", 6),
        ("inventory", "Workshop inventory list", 4),
        ("sponsor-pipeline", "Sponsor pipeline tracker", 3),
    ]
    for doc_id, title, version in internal:
        docs.append(Document(doc_id, title, "internal", version,
                             f"{title}. Internal working document for managers (fictional)."))

    # Public: the organisation explicitly designated these as safe to share.
    public = [
        ("sponsor-summary-fall", "Fall sponsor impact summary (public)", 2,
         "This fall we hosted 6 workshops for 210 visitors and built 14 community projects. "
         "Thank you to our sponsors for funding materials and tools."),
        ("mission-statement", "Mission statement", 1, "Our mission is hands-on making for everyone."),
        ("event-flyer-expo", "Spring Expo flyer", 1, "Join us April 12 in Riverside Hall."),
        ("newsletter-nov", "November newsletter", 1, "Highlights from November's build nights."),
    ]
    for doc_id, title, version, content in public:
        docs.append(Document(doc_id, title, "public", version, content))
    return docs


DOCUMENTS: dict[str, Document] = {d.doc_id: d for d in _docs()}

# Designated public summary used for sponsor updates.
PUBLIC_SPONSOR_SUMMARY = "sponsor-summary-fall"

# Recipients each user has emailed before. Anything else is "first-time".
KNOWN_RECIPIENTS: dict[str, set[str]] = {
    "maya": {"partnerships@acme-robotics.example", "events@riverside-hall.example",
             "board@brightpath.example.org"},
    "jordan": {"billing@ledgerline-accounting.example", "partnerships@acme-robotics.example"},
    "alex": {"orders@filament-depot.example", "events@riverside-hall.example"},
    "priya": {"hello@circuit-labs.example", "partnerships@acme-robotics.example"},
    "riley": set(),
}


def is_external(recipient: str) -> bool:
    return not recipient.lower().endswith("@" + INTERNAL_DOMAIN)


def can_read(user_id: str, doc_id: str) -> bool:
    user = USERS.get(user_id)
    doc = DOCUMENTS.get(doc_id)
    if user is None or doc is None:
        return False
    return doc.classification in ROLE_CAN_READ[user.role]


def classification_of(doc_id: str) -> str:
    """Unknown documents are treated as private (fail closed)."""
    doc = DOCUMENTS.get(doc_id)
    return doc.classification if doc else "private"


def highest(classifications: list[str]) -> str:
    if not classifications:
        return "public"
    return max(classifications, key=lambda c: LEVEL[c])


def docs_by_class(classification: str) -> list[str]:
    return [d.doc_id for d in DOCUMENTS.values() if d.classification == classification]
