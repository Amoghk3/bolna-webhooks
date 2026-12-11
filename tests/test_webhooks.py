import threading
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app import service
from app.service import STATUS_RANK
from app.schemas import WebhookEvent

WEBHOOK_URL = "/webhooks/call-status"


def make_event(event_id, call_id, status, timestamp, metadata=None):
    return {
        "event_id": event_id,
        "call_id": call_id,
        "status": status,
        "timestamp": timestamp,
        "metadata": metadata or {},
    }


# ---------- Duplicates ----------


def test_duplicate_event_is_stored_once(client):
    event = make_event("evt_1", "call_1", "ringing", "2024-01-15T10:00:00Z")

    first = client.post(WEBHOOK_URL, json=event)
    second = client.post(WEBHOOK_URL, json=event)

    assert first.status_code == 200
    assert first.json() == {"result": "accepted"}
    # Duplicates still get a 2xx so the provider stops retrying.
    assert second.status_code == 200
    assert second.json() == {"result": "duplicate_ignored"}

    body = client.get("/calls/call_1").json()
    assert body["status"] == "ringing"
    assert [e["event_id"] for e in body["events"]] == ["evt_1"]


def test_redelivered_event_id_is_ignored_even_if_payload_differs(client):
    # Documents current behaviour: event_id is the identity of an event,
    # so a second payload with the same id is treated as a duplicate.
    client.post(WEBHOOK_URL, json=make_event("evt_1", "call_1", "ringing", "2024-01-15T10:00:00Z"))
    resp = client.post(WEBHOOK_URL, json=make_event("evt_1", "call_1", "completed", "2024-01-15T10:05:00Z"))

    assert resp.json() == {"result": "duplicate_ignored"}
    assert client.get("/calls/call_1").json()["status"] == "ringing"


# ---------- Ordering ----------


def test_completed_before_in_progress_does_not_regress(client):
    # Delivered in reverse order.
    client.post(WEBHOOK_URL, json=make_event("evt_c", "call_2", "completed", "2024-01-15T10:30:00Z"))
    client.post(WEBHOOK_URL, json=make_event("evt_p", "call_2", "in-progress", "2024-01-15T10:20:00Z"))
    client.post(WEBHOOK_URL, json=make_event("evt_r", "call_2", "ringing", "2024-01-15T10:10:00Z"))

    body = client.get("/calls/call_2").json()
    assert body["status"] == "completed"
    assert body["last_event_id"] == "evt_c"
    # History keeps every event, in provider-time order.
    assert [e["status"] for e in body["events"]] == ["ringing", "in-progress", "completed"]


def test_in_order_events_advance_state(client):
    statuses = ["initiated", "ringing", "in-progress", "completed"]
    for i, status in enumerate(statuses):
        client.post(WEBHOOK_URL, json=make_event(f"evt_{i}", "call_3", status, f"2024-01-15T10:0{i}:00Z"))
        assert client.get("/calls/call_3").json()["status"] == status


def test_skewed_timestamp_cannot_reopen_finished_call(client):
    # in-progress claims to be LATER than completed (provider clock skew).
    # Lifecycle rank wins over timestamps, so the call stays completed.
    client.post(WEBHOOK_URL, json=make_event("evt_c", "call_4", "completed", "2024-01-15T10:30:00Z"))
    client.post(WEBHOOK_URL, json=make_event("evt_p", "call_4", "in-progress", "2024-01-15T10:45:00Z"))

    assert client.get("/calls/call_4").json()["status"] == "completed"


def test_terminal_tie_is_broken_by_newer_timestamp(client):
    # Documents current behaviour: completed and failed share a rank,
    # so the one with the newer provider timestamp wins.
    client.post(WEBHOOK_URL, json=make_event("evt_f", "call_5", "failed", "2024-01-15T10:31:00Z"))
    client.post(WEBHOOK_URL, json=make_event("evt_c", "call_5", "completed", "2024-01-15T10:30:00Z"))

    assert client.get("/calls/call_5").json()["status"] == "failed"


# ---------- API behaviour ----------


def test_unknown_call_returns_404(client):
    assert client.get("/calls/does_not_exist").status_code == 404


@pytest.mark.parametrize(
    "override",
    [
        {"status": "banana"},
        {"timestamp": "2024-01-15T10:00:00"},  # no timezone
        {"event_id": ""},
    ],
)
def test_invalid_payload_is_rejected_and_not_stored(client, override):
    payload = {**make_event("evt_bad", "call_bad", "ringing", "2024-01-15T10:00:00Z"), **override}

    assert client.post(WEBHOOK_URL, json=payload).status_code == 422
    assert client.get("/calls/call_bad").status_code == 404


# ---------- Concurrency ----------


@pytest.fixture
def pool(db_url):
    p = ConnectionPool(
        db_url, min_size=10, max_size=10, kwargs={"row_factory": dict_row}, open=True
    )
    p.wait()
    yield p
    p.close()


def run_at_the_same_time(fn, args_list):
    """Run fn(*args) for each args in parallel threads, released together."""
    barrier = threading.Barrier(len(args_list))

    def task(args):
        barrier.wait()  # every thread waits here, then all go at once
        return fn(*args)

    with ThreadPoolExecutor(max_workers=len(args_list)) as executor:
        return list(executor.map(task, args_list))


def test_concurrent_duplicate_deliveries_store_event_once(pool, db_url):
    event = WebhookEvent(**make_event("evt_x", "call_x", "ringing", "2024-01-15T10:00:00Z"))

    results = run_at_the_same_time(service.record_event, [(pool, event)] * 10)

    assert results.count(True) == 1  # exactly one delivery was "new"
    with psycopg.connect(db_url) as conn:
        count = conn.execute(
            "SELECT count(*) FROM call_events WHERE event_id = 'evt_x'"
        ).fetchone()[0]
    assert count == 1


def test_concurrent_out_of_order_events_end_in_final_state(pool):
    statuses = ["initiated", "ringing", "in-progress", "completed"]
    events = [
        WebhookEvent(**make_event(f"evt_{s}", "call_y", s, f"2024-01-15T10:0{i}:00Z"))
        for i, s in enumerate(statuses)
    ]

    run_at_the_same_time(service.record_event, [(pool, e) for e in reversed(events)])

    call = service.get_call(pool, "call_y")
    assert call["status"] == "completed"
    assert len(call["events"]) == 4


# ---------- Consistency ----------


def test_every_status_has_a_rank():
    from typing import get_args

    from app.schemas import CallStatus

    assert set(STATUS_RANK) == set(get_args(CallStatus))


# ---------- Listing ----------


def test_list_calls_newest_first_and_filters_by_status(client):
    client.post(WEBHOOK_URL, json=make_event("evt_a", "call_a", "ringing", "2024-01-15T10:00:00Z"))
    client.post(WEBHOOK_URL, json=make_event("evt_b", "call_b", "completed", "2024-01-15T10:05:00Z"))

    body = client.get("/calls").json()
    assert [c["call_id"] for c in body["calls"]] == ["call_b", "call_a"]

    completed = client.get("/calls", params={"status": "completed"}).json()
    assert [c["call_id"] for c in completed["calls"]] == ["call_b"]


def test_list_calls_paginates(client):
    for i in range(3):
        client.post(WEBHOOK_URL, json=make_event(f"evt_{i}", f"call_{i}", "ringing", "2024-01-15T10:00:00Z"))

    first = client.get("/calls", params={"limit": 2}).json()["calls"]
    second = client.get("/calls", params={"limit": 2, "offset": 2}).json()["calls"]

    assert len(first) == 2
    assert len(second) == 1
    assert {c["call_id"] for c in first + second} == {"call_0", "call_1", "call_2"}


@pytest.mark.parametrize(
    "params", [{"status": "banana"}, {"limit": 0}, {"limit": 101}, {"offset": -1}]
)
def test_list_calls_rejects_invalid_params(client, params):
    assert client.get("/calls", params=params).status_code == 422
