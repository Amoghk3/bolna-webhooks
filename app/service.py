from typing import Any

from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from app.schemas import WebhookEvent

# Position of each status in the call lifecycle. A call's state only moves
# forward. completed and failed are both terminal, so they share the top rank.
STATUS_RANK = {
    "initiated": 0,
    "ringing": 1,
    "in-progress": 2,
    "completed": 3,
    "failed": 3,
}

# Inserts the event unless its event_id is already stored.
# RETURNING yields a row only when a new row was actually inserted.
INSERT_EVENT = """
INSERT INTO call_events (event_id, call_id, status, event_ts, metadata)
VALUES (%(event_id)s, %(call_id)s, %(status)s, %(event_ts)s, %(metadata)s)
ON CONFLICT (event_id) DO NOTHING
RETURNING event_id
"""

# Creates the call's state row, or advances it if this event is further along
# in the lifecycle (or same stage but newer). Older/late events change nothing.
UPSERT_CALL = """
INSERT INTO calls (call_id, status, status_rank, status_ts, last_event_id)
VALUES (%(call_id)s, %(status)s, %(rank)s, %(event_ts)s, %(event_id)s)
ON CONFLICT (call_id) DO UPDATE
SET status        = EXCLUDED.status,
    status_rank   = EXCLUDED.status_rank,
    status_ts     = EXCLUDED.status_ts,
    last_event_id = EXCLUDED.last_event_id,
    updated_at    = now()
WHERE EXCLUDED.status_rank > calls.status_rank
   OR (EXCLUDED.status_rank = calls.status_rank
       AND EXCLUDED.status_ts > calls.status_ts)
"""

SELECT_CALL = """
SELECT call_id, status, status_ts AS status_timestamp, last_event_id, updated_at
FROM calls
WHERE call_id = %(call_id)s
"""

SELECT_CALL_EVENTS = """
SELECT event_id, status, event_ts AS "timestamp", received_at, metadata
FROM call_events
WHERE call_id = %(call_id)s
ORDER BY event_ts, received_at
"""


def check_db(pool: ConnectionPool) -> None:
    with pool.connection() as conn:
        conn.execute("SELECT 1")


def record_event(pool: ConnectionPool, event: WebhookEvent) -> bool:
    """Store a webhook event and update the call's current state.

    Both writes happen in one transaction. Returns True if the event was new,
    False if this event_id was already stored (nothing is changed then).
    """
    params = {
        "event_id": event.event_id,
        "call_id": event.call_id,
        "status": event.status,
        "event_ts": event.timestamp,
        "metadata": Jsonb(event.metadata),
        "rank": STATUS_RANK[event.status],
    }
    with pool.connection() as conn:
        inserted = conn.execute(INSERT_EVENT, params).fetchone()
        if inserted is None:
            return False
        conn.execute(UPSERT_CALL, params)
    return True


def get_call(pool: ConnectionPool, call_id: str) -> dict[str, Any] | None:
    """Return the call's current state and event history, or None if unknown."""
    params = {"call_id": call_id}
    with pool.connection() as conn:
        call = conn.execute(SELECT_CALL, params).fetchone()
        if call is None:
            return None
        events = conn.execute(SELECT_CALL_EVENTS, params).fetchall()
    return {**call, "events": events}


# The ::text cast lets Postgres know the parameter's type even when it's NULL.
LIST_CALLS = """
SELECT call_id, status, status_ts AS status_timestamp, last_event_id, updated_at
FROM calls
WHERE (%(status)s::text IS NULL OR status = %(status)s)
ORDER BY updated_at DESC, call_id
LIMIT %(limit)s OFFSET %(offset)s
"""


def list_calls(
    pool: ConnectionPool, status: str | None, limit: int, offset: int
) -> list[dict[str, Any]]:
    """Return calls, most recently updated first, optionally filtered by status."""
    params = {"status": status, "limit": limit, "offset": offset}
    with pool.connection() as conn:
        return conn.execute(LIST_CALLS, params).fetchall()
