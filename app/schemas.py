from datetime import datetime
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


class CallEventOut(BaseModel):
    event_id: str
    status: CallStatus
    timestamp: datetime  # provider's time
    received_at: datetime  # our time
    metadata: dict[str, Any]


class CallSummary(BaseModel):
    call_id: str
    status: CallStatus
    status_timestamp: datetime  # provider time of the event that set status
    last_event_id: str
    updated_at: datetime


class CallStateResponse(CallSummary):
    events: list[CallEventOut]  # every distinct event, in provider-time order


class CallListResponse(BaseModel):
    calls: list[CallSummary]
    limit: int
    offset: int
