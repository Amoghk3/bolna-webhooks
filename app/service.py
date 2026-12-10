from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from app.schemas import WebhookEvent

# Inserts the event unless its event_id is already stored.
# RETURNING yields a row only when a new row was actually inserted.
INSERT_EVENT = """
INSERT INTO call_events (event_id, call_id, status, event_ts, metadata)
VALUES (%(event_id)s, %(call_id)s, %(status)s, %(event_ts)s, %(metadata)s)
ON CONFLICT (event_id) DO NOTHING
RETURNING event_id
"""


def check_db(pool: ConnectionPool) -> None:
    with pool.connection() as conn:
        conn.execute("SELECT 1")


def record_event(pool: ConnectionPool, event: WebhookEvent) -> bool:
    """Store a webhook event.

    Returns True if the event was new, False if this event_id was already stored.
    """
    with pool.connection() as conn:
        inserted = conn.execute(
            INSERT_EVENT,
            {
                "event_id": event.event_id,
                "call_id": event.call_id,
                "status": event.status,
                "event_ts": event.timestamp,
                "metadata": Jsonb(event.metadata),
            },
        ).fetchone()
    return inserted is not None
