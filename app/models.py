import re
from datetime import datetime, timezone
from enum import StrEnum
from typing import Annotated

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    Field,
    JsonValue,
    StringConstraints,
    field_serializer,
    field_validator,
)


class CallStatus(StrEnum):
    INITIATED = "initiated"
    RINGING = "ringing"
    IN_PROGRESS = "in-progress"
    COMPLETED = "completed"
    FAILED = "failed"


def reject_dot_segments(value: str) -> str:
    if value in {".", ".."}:
        raise ValueError("call_id must be a usable URL path segment")
    return value


CallId = Annotated[
    str,
    StringConstraints(
        strict=True, min_length=1, max_length=255, pattern=r"^[^/\x00]+$"
    ),
    AfterValidator(reject_dot_segments),
]
EventId = Annotated[
    str,
    StringConstraints(strict=True, min_length=1, max_length=255, pattern=r"^[^\x00]+$"),
]

# Accept the webhook's string format, not Pydantic's alternative Unix timestamps.
TIMESTAMP_FORMAT = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})"
)


class WebhookEvent(BaseModel):
    call_id: CallId
    event_id: EventId
    status: CallStatus
    timestamp: AwareDatetime
    metadata: dict[str, JsonValue] = Field(default_factory=dict)

    @field_validator("timestamp", mode="before")
    @classmethod
    def require_timestamp_string(cls, value: object) -> str:
        if not isinstance(value, str) or not TIMESTAMP_FORMAT.fullmatch(value):
            raise ValueError("timestamp must be an ISO 8601 datetime with a timezone")
        return value


class CallState(BaseModel):
    call_id: str
    event_id: str
    status: CallStatus
    timestamp: AwareDatetime
    metadata: dict[str, JsonValue]

    @field_serializer("timestamp", when_used="json")
    def serialize_utc_timestamp(self, value: datetime) -> str:
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


class WebhookReceipt(BaseModel):
    received: bool = True
