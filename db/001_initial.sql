BEGIN;

-- The same rule validates allowed statuses and orders them in the upsert.
CREATE FUNCTION call_status_rank(status TEXT) RETURNS SMALLINT
LANGUAGE SQL IMMUTABLE STRICT PARALLEL SAFE
AS $$
    SELECT (CASE status
        WHEN 'initiated'   THEN 1
        WHEN 'ringing'     THEN 2
        WHEN 'in-progress' THEN 3
        WHEN 'completed'   THEN 4
        WHEN 'failed'      THEN 4
    END)::SMALLINT;
$$;

CREATE TABLE call_events (
    call_id TEXT NOT NULL,
    event_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (call_status_rank(status) IS NOT NULL),
    occurred_at TIMESTAMPTZ NOT NULL,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(metadata) = 'object'),
    PRIMARY KEY (call_id, event_id)
);

CREATE TABLE calls (
    call_id TEXT PRIMARY KEY,
    status TEXT NOT NULL CHECK (call_status_rank(status) IS NOT NULL),
    status_at TIMESTAMPTZ NOT NULL,
    current_event_id TEXT NOT NULL,
    FOREIGN KEY (call_id, current_event_id) REFERENCES call_events (call_id, event_id)
);

COMMIT;
