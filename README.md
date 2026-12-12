# Bolna call status webhook service

A FastAPI and PostgreSQL service that tracks call state even when webhooks arrive late or more than once.

## Run locally

With Docker running and Docker Compose installed, start the API and database from the repository root:

```sh
docker compose up --build
```

The API is at `http://localhost:8000` and interactive docs are at `/docs`. No telephony provider account is needed. PostgreSQL data persists across restarts; `docker compose down -v` deletes the local database volume.

If you're not using Docker, create a fresh local PostgreSQL database and export `DATABASE_URL` with its connection string. With `psql` and [`uv`](https://docs.astral.sh/uv/) installed, run:

```sh
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f db/001_initial.sql
uv run --locked --python 3.13 uvicorn app.main:app
```

## Try it

Send `completed` first, then an earlier `in-progress` event:

```sh
curl -sS -X POST http://localhost:8000/webhooks/call-events \
  -H 'Content-Type: application/json' \
  -d '{"event_id":"evt_003","call_id":"call_xyz","status":"completed","timestamp":"2024-01-15T10:30:00Z","metadata":{"duration_seconds":42}}'

curl -sS -X POST http://localhost:8000/webhooks/call-events \
  -H 'Content-Type: application/json' \
  -d '{"event_id":"evt_002","call_id":"call_xyz","status":"in-progress","timestamp":"2024-01-15T10:29:00Z"}'

curl -sS http://localhost:8000/calls/call_xyz
```

The POSTs return `200` with `{"received":true}`. The GET returns `completed`, with the timestamp and metadata from `evt_003`. Repeating either POST returns the same acknowledgement without adding a history row. An unknown call returns `404`; invalid webhook fields return `422`.

## Key decisions

- **Duplicates:** PostgreSQL enforces uniqueness on `(call_id, event_id)`. This assumes each retry preserves both IDs; the brief doesn't promise that event IDs are globally unique.
- **Ordering:** Compare lifecycle rank first, then event timestamp, then event ID. `completed` and `failed` share the same terminal rank. The ID tie-breaker makes the result independent of delivery order and does not imply chronology.
- **Atomicity:** Save each new event and conditionally upsert the current call in one transaction. This prevents a failed state update from leaving an event marked as processed. The conditional update runs against the current database row so concurrent deliveries cannot move a call backwards.

See [design and assumptions](docs/design.md) for the schema and endpoint contracts.

## Tests

With [`uv`](https://docs.astral.sh/uv/) installed and Compose running, run:

```sh
TEST_DATABASE_URL=postgresql://bolna:bolna@127.0.0.1:5433/bolna uv run --locked --python 3.13 pytest
```

The integration tests apply the real schema in a temporary PostgreSQL schema per test. You can point `TEST_DATABASE_URL` at another local test database if the user has permission to create schemas there.

## Known gaps and what I'd do with more time

This is a local demo: it accepts unsigned webhooks and retains event history indefinitely. Verify provider signatures before exposing it publicly.

**What I'd do differently:** Replace the per-request PostgreSQL connections with a bounded connection pool, then load-test bursts across many calls and bursts targeting one call. The first tests connection capacity; the second exposes contention on the same call row. The current concurrency test checks correctness, not throughput or latency under load.
