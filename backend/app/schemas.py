"""Request schemas. FastAPI rejects anything that doesn't match with a 422."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, Field, model_validator

from . import catalog

EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


def _known_user(v: str) -> str:
    if v not in catalog.USERS:
        raise ValueError(f"unknown user '{v}'")
    return v


UserId = Annotated[str, AfterValidator(_known_user)]


class ReadParams(BaseModel):
    doc_id: str = Field(min_length=1, max_length=100)


class DraftParams(BaseModel):
    draft_id: str = Field(min_length=1, max_length=100)
    source_doc_ids: list[str] = Field(default_factory=list, max_length=50)
    subject: str = Field(default="", max_length=300)
    body: str = Field(default="", max_length=5000)


class SendParams(BaseModel):
    draft_id: str | None = None
    recipient: str = Field(pattern=EMAIL_PATTERN, max_length=254)
    subject: str = Field(default="", max_length=300)
    body: str = Field(default="", max_length=5000)
    attachments: list[str] = Field(default_factory=list, max_length=20)


PARAMS = {"read_document": ReadParams, "create_draft": DraftParams, "request_send": SendParams}


class Event(BaseModel):
    event_id: str | None = None
    t: float = Field(ge=0, le=7 * 24 * 3600, description="Seconds since session start")
    actor: str
    action: Literal["read_document", "create_draft", "request_send"]
    params: dict[str, Any]

    @model_validator(mode="after")
    def check_params(self) -> "Event":
        self.params = PARAMS[self.action].model_validate(self.params).model_dump()
        return self


class ScoreRequest(BaseModel):
    actor: UserId
    events: list[Event] = Field(max_length=2000)

    @model_validator(mode="after")
    def same_actor(self) -> "ScoreRequest":
        if any(e.actor != self.actor for e in self.events):
            raise ValueError("every event must have the session's actor")
        return self


class ApproveRequest(BaseModel):
    approver: UserId


class MessageFields(BaseModel):
    recipient: str = Field(pattern=EMAIL_PATTERN, max_length=254)
    subject: str = Field(min_length=1, max_length=300)
    body: str = Field(min_length=1, max_length=5000)
    attachments: list[str] = Field(default_factory=list, max_length=20)


class EditRequest(MessageFields):
    editor: UserId


class ExecuteRequest(MessageFields):
    requester: UserId
