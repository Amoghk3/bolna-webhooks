# Call status webhooks

A small FastAPI + PostgreSQL service that receives call-status webhooks from telephony
providers and returns the correct current state of any call, even when events arrive
duplicated or out of order.

## Quick start

Requires Docker.

```bash
docker compose up --build
```

This starts PostgreSQL, applies database migrations, and serves the API at
http://localhost:8000. Interactive API docs are at http://localhost:8000/docs.

If port 5432 or 8000 is already in use on your machine, change the left-hand number of
the `ports` mapping in `docker-compose.yml`.

### Try it

Send a call's events in reverse order, including a duplicate:

```bash
curl -X POST localhost:8000/webhooks/call-status -H 'content-type: application/json' \
  -d '{"event_id":"evt_c","call_id":"call_1","status":"completed","timestamp":"2024-01-15T10:30:00Z"}'
curl -X POST localhost:8000/webhooks/call-status -H 'content-type: application/json' \
  -d '{"event_id":"evt_p","call_id":"call_1","status":"in-progress","timestamp":"2024-01-15T10:20:00Z"}'
curl -X POST localhost:8000/webhooks/call-status -H 'content-type: application/json' \
  -d '{"event_id":"evt_c","call_id":"call_1","status":"completed","timestamp":"2024-01-15T10:30:00Z"}'

curl localhost:8000/calls/call_1
```

The call stays `completed`, the late `in-progress` is kept in the history but does not
change the state, and the duplicate is stored once.

## API

| Method | Path | Response |
|---|---|---|
| `POST` | `/webhooks/call-status` | `200 {"result": "accepted"}` for a new event, `200 {"result": "duplicate_ignored"}` for a repeat, `422` for an invalid payload |
| `GET` | `/calls?status=&limit=&offset=` | `200` with calls, most recently updated first. Optional `status` filter; `limit` 1-100 (default 50) |
| `GET` | `/calls/{call_id}` | `200` with current state and event history, `404` if the call is unknown |
| `GET` | `/health` | `200 {"status": "ok"}` when the database is reachable |

Example `GET /calls/call_1` response:

```json
{
  "call_id": "call_1",
  "status": "completed",
  "status_timestamp": "2024-01-15T10:30:00Z",
  "last_event_id": "evt_c",
  "updated_at": "2026-12-11T05:32:56.874520Z",
  "events": [
    {"event_id": "evt_p", "status": "in-progress", "timestamp": "2024-01-15T10:20:00Z", "received_at": "2026-12-11T05:32:56.888383Z", "metadata": {}},
    {"event_id": "evt_c", "status": "completed",   "timestamp": "2024-01-15T10:30:00Z", "received_at": "2026-12-11T05:32:56.874520Z", "metadata": {}}
  ]
}
```

`timestamp` is when the provider says the event happened; `received_at` is when this
service received it. Here they are in opposite orders, which shows the reordering.

## How duplicates are handled

`event_id` is the primary key of the `call_events` table. Each event is stored with:

```sql
INSERT INTO call_events (...) VALUES (...)
ON CONFLICT (event_id) DO NOTHING
RETURNING event_id
```

If the event is new, it is inserted and `RETURNING` gives back a row. If the `event_id`
already exists, nothing is inserted and no row comes back, so the service knows it is a
duplicate and does not touch the call's state.

- **Safe under concurrency.** The unique index decides, not application code. If two
  identical deliveries arrive at the same moment, the second waits for the first to
  commit and then does nothing. A "check, then insert" approach would race.
- **No exception path.** In PostgreSQL a failed statement aborts the transaction, so
  `ON CONFLICT` is used instead of inserting and catching a unique-violation error.
- **Duplicates return 200.** A duplicate is usually a provider retry after it missed our
  first response. Returning an error would trigger more retries.

## How ordering is handled

Each status has a rank in the call lifecycle:

| Status | Rank |
|---|---|
| `initiated` | 0 |
| `ringing` | 1 |
| `in-progress` | 2 |
| `completed`, `failed` | 3 |

The `calls` table holds one row per call with its current status. Every new event is
applied with a single atomic upsert:

```sql
INSERT INTO calls (...) VALUES (...)
ON CONFLICT (call_id) DO UPDATE SET ...
WHERE EXCLUDED.status_rank > calls.status_rank
   OR (EXCLUDED.status_rank = calls.status_rank AND EXCLUDED.status_ts > calls.status_ts)
```

An event moves the call forward only if it is further along the lifecycle, or at the same
stage with a newer provider timestamp. Older events are still stored in `call_events`, so
the full history is preserved, but they never move the state backwards.

- **Rank before timestamp.** Provider timestamps can be skewed. A call that has completed
  cannot become in-progress again, so lifecycle order is the stronger signal and
  timestamps only break ties within a stage. A test sends an `in-progress` event with a
  *later* timestamp than `completed` and checks the call stays `completed`.
- **Atomic.** The comparison happens inside PostgreSQL while it holds the row lock, so
  concurrent events for the same call cannot overwrite each other. Reading the state in
  Python, comparing, and writing it back would race.
- **One transaction.** Recording the event and updating the state commit together. If
  the state update failed after the event was stored, the provider's retry would look
  like a duplicate and the state would never be updated.

## Data model

**`call_events`**: append-only log of every distinct event.
`event_id` (PK), `call_id`, `status`, `event_ts`, `metadata` (JSONB), `received_at`.
Indexed on `(call_id, event_ts)` for fetching a call's history in order.

**`calls`**: current state, one row per call.
`call_id` (PK), `status`, `status_rank`, `status_ts`, `last_event_id`, `updated_at`.

Both are timezone-aware (`TIMESTAMPTZ`), and incoming timestamps must include a timezone.

## Project structure

```
app/
  config.py    settings from environment variables (.env supported)
  db.py        connection pool and FastAPI dependency
  models.py    SQLAlchemy table definitions, used only by Alembic
  schemas.py   Pydantic request and response models
  service.py   business logic and SQL
  router.py    HTTP endpoints
  main.py      app setup
alembic/       database migrations
tests/         tests against a real PostgreSQL database
```

The router handles HTTP only and the service handles data only. The service opens the
transaction, so it commits before the endpoint returns 200.

## Running tests locally

Requires Python 3.14 (the version used for development and in the Docker image).

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
docker compose up -d db
pytest -v
```

Tests run against a separate `bolna_test` database in the same PostgreSQL container. The
test setup creates it if needed, applies the migrations, and empties the tables before
each test. There are no mocks: the guarantees being tested come from PostgreSQL itself.

What is covered:

- duplicate delivery is stored once and does not change state
- a redelivered `event_id` with a different payload is ignored
- `completed` before `in-progress` (and `ringing`) does not regress the state
- in-order events advance the state step by step
- a skewed timestamp cannot reopen a finished call
- `completed` vs `failed` tie-break (documents current behaviour)
- validation: unknown status, timestamp without timezone, empty `event_id`
- 10 concurrent deliveries of the same event store it exactly once
- concurrent out-of-order events for one call end in the correct final state
- every status has a lifecycle rank

## Key decisions

- **Raw SQL at runtime, SQLAlchemy only for the schema.** Correctness depends on two
  PostgreSQL upserts, so they are written explicitly with psycopg. The usual ORM
  pattern (load an object, change it, save it) would introduce the read-modify-write race
  described above. SQLAlchemy models plus Alembic give a versioned, reproducible schema.
- **Migrations run before the server starts** in the container
  (`alembic upgrade head && exec uvicorn ...`).
- **Strict validation.** Unknown statuses and timestamps without a timezone return 422.
  A timestamp without a timezone is ambiguous, and storing it wrongly would silently
  break ordering.
- **Event history is returned with the state**, so a single response explains why a call
  is in its current state.
- **Connections are checked before use**, so a database restart does not surface as a
  failed request.
- **Pinned dependencies** and the same Python version locally and in Docker, so the
  reviewer runs exactly what was tested.

## Known gaps

- **`event_id` is assumed to be globally unique.** With several providers, the
  deduplication key would need to be `(provider, event_id)`.
- **Same `event_id` with a different payload is silently ignored.** Payloads should be
  compared and mismatches logged.
- **`completed` vs `failed` for the same call** is decided by the newer timestamp. This
  needs a business rule.
- **No webhook authentication.** Providers usually sign requests (for example an HMAC
  header) and the service should verify that signature.
- **Status values are validated in the application only**, not by a database constraint.
- **Migrations run on API startup**, which can race with several replicas. In production
  they should run as a separate deploy step.
- **No logging or metrics** for duplicates and late events.
- **Event history is not paginated.**
- **`GET /calls` uses offset pagination**, which can skip or repeat calls that are
  updated between page requests. Keyset (cursor) pagination would fix this.
- **Connection pool size uses the library default** and is not configurable.

## One thing I'd do differently with more time

I'd replace the single rank number with an explicit model of the call lifecycle: a set of
allowed transitions, and a defined policy for terminal states (for example, the first
terminal status by provider timestamp wins, and later conflicting ones are recorded and
flagged).

The rank treats every forward jump as valid, so it can't tell a normal history from an
impossible one, such as a call that is both `completed` and `failed`, or `completed`
without ever being answered. Today those pass silently, and the `completed` vs `failed`
conflict is settled by timestamps alone. Because events arrive out of order, the check
can't reject an event on arrival (the missing step may simply be late), so it would run
over the call's full event history and flag calls whose history doesn't fit.

## AI assistance

I used an AI assistant (Claude) as a pair programmer while building this. I reviewed,
ran and tested every change, and I can explain each decision above.
