from fastapi import APIRouter, Depends, HTTPException, Query
from psycopg_pool import ConnectionPool

from app import service
from app.db import get_pool
from app.schemas import (
    CallListResponse,
    CallStateResponse,
    CallStatus,
    IngestResponse,
    WebhookEvent,
)

router = APIRouter()


@router.get("/health")
def health(pool: ConnectionPool = Depends(get_pool)):
    service.check_db(pool)
    return {"status": "ok"}


@router.post("/webhooks/call-status", response_model=IngestResponse)
def receive_call_status(
    event: WebhookEvent, pool: ConnectionPool = Depends(get_pool)
):
    is_new = service.record_event(pool, event)
    return IngestResponse(result="accepted" if is_new else "duplicate_ignored")


@router.get("/calls", response_model=CallListResponse)
def list_calls(
    status: CallStatus | None = None,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    pool: ConnectionPool = Depends(get_pool),
):
    calls = service.list_calls(pool, status=status, limit=limit, offset=offset)
    return CallListResponse(calls=calls, limit=limit, offset=offset)


@router.get("/calls/{call_id}", response_model=CallStateResponse)
def get_call(call_id: str, pool: ConnectionPool = Depends(get_pool)):
    call = service.get_call(pool, call_id)
    if call is None:
        raise HTTPException(status_code=404, detail="call not found")
    return call
