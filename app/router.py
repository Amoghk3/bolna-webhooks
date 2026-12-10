from fastapi import APIRouter, Depends
from psycopg_pool import ConnectionPool

from app import service
from app.db import get_pool
from app.schemas import IngestResponse, WebhookEvent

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
