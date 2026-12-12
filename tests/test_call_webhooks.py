from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

WEBHOOK_PATH = "/webhooks/call-events"
CALL_PATH = "/calls/call_xyz"


def event(event_id, status, timestamp="2024-01-15T10:30:00Z", **fields):
    return {
        "call_id": "call_xyz",
        "event_id": event_id,
        "status": status,
        "timestamp": timestamp,
        **fields,
    }


def send(client, payload):
    response = client.post(WEBHOOK_PATH, json=payload)
    assert response.status_code == 200, response.text
    assert response.json() == {"received": True}


def test_retry_does_not_add_a_row_or_change_state(client, db):
    payload = event("evt_003", "completed", metadata={"duration_seconds": 42})
    send(client, payload)
    send(client, payload)

    response = client.get(CALL_PATH)
    assert response.status_code == 200
    assert response.json() == payload
    assert db.execute("SELECT count(*) FROM call_events").fetchone() == (1,)
    assert db.execute("SELECT count(*) FROM calls").fetchone() == (1,)


def test_two_calls_can_share_an_event_id(client, db):
    send(client, event("evt_001", "ringing"))
    send(client, event("evt_001", "failed", call_id="other_call"))

    assert client.get(CALL_PATH).json()["status"] == "ringing"
    assert client.get("/calls/other_call").json()["status"] == "failed"
    assert db.execute("SELECT count(*) FROM call_events").fetchone() == (2,)


@pytest.mark.parametrize("terminal_first", [True, False])
def test_lifecycle_beats_timestamp_in_either_arrival_order(client, db, terminal_first):
    completed = event("evt_003", "completed", metadata={"winner": True})
    in_progress = event("evt_002", "in-progress", "2024-01-15T10:31:00Z")
    payloads = [completed, in_progress] if terminal_first else [in_progress, completed]

    for payload in payloads:
        send(client, payload)

    assert client.get(CALL_PATH).json() == completed
    assert db.execute("SELECT count(*) FROM call_events").fetchone() == (2,)


def test_timestamp_breaks_a_lifecycle_tie_before_event_id(client):
    send(client, event("evt_999", "completed"))
    send(client, event("evt_001", "failed", "2024-01-15T10:31:00Z"))
    send(client, event("evt_998", "completed", "2024-01-15T10:29:00Z"))

    assert client.get(CALL_PATH).json() == event(
        "evt_001", "failed", "2024-01-15T10:31:00Z", metadata={}
    )


@pytest.mark.parametrize("winner_first", [True, False])
def test_event_id_breaks_a_tie_between_equal_instants(client, winner_first):
    smaller = event("evt_101", "completed")
    larger = event("evt_102", "failed", "2024-01-15T11:30:00+01:00")
    payloads = [larger, smaller] if winner_first else [smaller, larger]

    for payload in payloads:
        send(client, payload)

    assert client.get(CALL_PATH).json() == event("evt_102", "failed", metadata={})


def test_concurrent_retries_and_status_updates(test_database, db):
    app = create_app(test_database)
    completed = event("evt_003", "completed", metadata={})
    in_progress = event("evt_002", "in-progress")
    start = Barrier(3)

    def deliver(payload):
        start.wait(timeout=5)
        with TestClient(app) as concurrent_client:
            send(concurrent_client, payload)

    with ThreadPoolExecutor(max_workers=3) as executor:
        list(executor.map(deliver, [completed, completed, in_progress]))

    with TestClient(app) as client:
        assert client.get(CALL_PATH).json() == completed
    assert db.execute("SELECT count(*) FROM call_events").fetchone() == (2,)
    assert db.execute("SELECT count(*) FROM calls").fetchone() == (1,)


def test_state_write_failure_rolls_back_event_insert(test_database, db):
    payload = event("evt_003", "completed", metadata={})
    db.execute(
        "ALTER TABLE calls ADD CONSTRAINT force_failure CHECK (status <> 'completed')"
    )
    with TestClient(create_app(test_database), raise_server_exceptions=False) as client:
        response = client.post(WEBHOOK_PATH, json=payload)
        assert response.status_code == 500
        assert db.execute("SELECT count(*) FROM call_events").fetchone() == (0,)
        assert client.get(CALL_PATH).status_code == 404

        db.execute("ALTER TABLE calls DROP CONSTRAINT force_failure")
        send(client, payload)
        assert client.get(CALL_PATH).json() == payload


def test_unknown_call_returns_404(client):
    assert client.get(CALL_PATH).status_code == 404


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("call_id", "team/call"),
        ("event_id", ""),
        ("status", "canceled"),
        ("timestamp", "2024-01-15T10:30:00"),
        ("timestamp", 1705314600),
        ("metadata", []),
    ],
)
def test_invalid_webhook_is_rejected(client, db, field, value):
    payload = event("evt_001", "ringing")
    payload[field] = value

    assert client.post(WEBHOOK_PATH, json=payload).status_code == 422
    assert db.execute("SELECT count(*) FROM call_events").fetchone() == (0,)
