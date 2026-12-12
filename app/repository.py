import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.models import CallState, WebhookEvent

INSERT_EVENT = """
    INSERT INTO call_events (call_id, event_id, status, occurred_at, metadata)
    VALUES (%(call_id)s, %(event_id)s, %(status)s, %(timestamp)s, %(metadata)s)
    ON CONFLICT (call_id, event_id) DO NOTHING
    RETURNING event_id
"""

# PostgreSQL compares the tuples from left to right, against the locked call row.
UPSERT_CALL = """
    INSERT INTO calls (call_id, current_event_id, status, status_at)
    VALUES (%(call_id)s, %(event_id)s, %(status)s, %(timestamp)s)
    ON CONFLICT (call_id) DO UPDATE
    SET current_event_id = EXCLUDED.current_event_id,
        status = EXCLUDED.status,
        status_at = EXCLUDED.status_at
    WHERE (
        call_status_rank(EXCLUDED.status),
        EXCLUDED.status_at,
        EXCLUDED.current_event_id COLLATE "C"
    ) > (
        call_status_rank(calls.status),
        calls.status_at,
        calls.current_event_id COLLATE "C"
    )
"""

SELECT_CALL = """
    SELECT calls.call_id, calls.current_event_id AS event_id, calls.status,
           calls.status_at AS timestamp, call_events.metadata
    FROM calls
    JOIN call_events ON call_events.call_id = calls.call_id
                    AND call_events.event_id = calls.current_event_id
    WHERE calls.call_id = %s
"""


class CallRepository:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def record_event(self, event: WebhookEvent) -> None:
        values = {
            "call_id": event.call_id,
            "event_id": event.event_id,
            "status": event.status.value,
            "timestamp": event.timestamp,
            "metadata": Jsonb(event.metadata),
        }
        # The connection context commits both statements or rolls them both back.
        with psycopg.connect(self.database_url, connect_timeout=5) as conn:
            inserted = conn.execute(INSERT_EVENT, values).fetchone()
            if inserted is not None:
                conn.execute(UPSERT_CALL, values)

    def get_call(self, call_id: str) -> CallState | None:
        with psycopg.connect(
            self.database_url, connect_timeout=5, row_factory=dict_row
        ) as conn:
            row = conn.execute(SELECT_CALL, (call_id,)).fetchone()
        return CallState.model_validate(row) if row is not None else None
