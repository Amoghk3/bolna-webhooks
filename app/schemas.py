from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, Field

CallStatus = Literal["initiated", "ringing", "in-progress", "completed", "failed"]


class WebhookEvent(BaseModel):
    """Payload a telephony provider POSTs for each call status change."""

    event_id: str = Field(min_length=1)
    call_id: str = Field(min_length=1)
    status: CallStatus
    timestamp: AwareDatetime
    metadata: dict[str, Any] = Field(default_factory=dict)


class IngestResponse(BaseModel):
    result: Literal["accepted", "duplicate_ignored"]
