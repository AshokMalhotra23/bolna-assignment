# Call status webhook service: design and assumptions

## Scope

Accept call status webhooks and return the current state of a call. Delivery can be duplicated, delayed, or concurrent. No real phone calls or provider account are needed to run the service. Use FastAPI and PostgreSQL; no queue or background worker is needed for this version.

## Assumptions

- `call_id` identifies one call lifecycle in the service's input namespace. A new call attempt gets a new `call_id`. The brief does not include a provider or account ID; a multi-provider integration would need to define how it namespaces IDs.
- An `event_id` is unique **within a call**. A retry keeps the same `(call_id, event_id)` and payload. If the same key arrives with a different valid payload, the first accepted payload stands; a correction must have a new event ID.
- Webhook timestamps describe when events occurred, not when the service received them. Require an ISO 8601 timestamp with an explicit time zone and compare timestamps as instants.
- Earlier lifecycle stages may be missing. A `completed` event can be the first event we see, and a non-terminal event cannot reopen a terminal call.

## HTTP API

| Endpoint | Contract |
| --- | --- |
| `POST /webhooks/call-events` | Accepts non-empty string IDs `call_id` and `event_id`, one of the five statuses below, a timezone-aware `timestamp` string, and optional object-valued `metadata` (defaults to `{}`). Returns `200 OK` with `{"received": true}` after the database transaction commits, including for duplicates. Invalid input returns `422`. A write failure is not acknowledged as success. |
| `GET /calls/{call_id}` | Returns `200 OK` with `call_id`, `event_id`, `status`, `timestamp`, and `metadata` from the winning event. Returns `404 Not Found` if the call is unknown. |

`GET` exposes the winning event's timestamp, not the arrival time or the time the row was last updated. Metadata is taken from that event, not merged across events.

## PostgreSQL model

| Table | Columns | Constraints |
| --- | --- | --- |
| `call_events` | `call_id TEXT`, `event_id TEXT`, `status TEXT`, `occurred_at TIMESTAMPTZ`, `metadata JSONB DEFAULT '{}'::jsonb` | Primary key on `(call_id, event_id)`. All columns are non-null; `status` is restricted to the allowed values. |
| `calls` | `call_id TEXT`, `status TEXT`, `status_at TIMESTAMPTZ`, `current_event_id TEXT` | Primary key on `call_id`. All columns are non-null; `status` is restricted to the allowed values. Composite foreign key `(call_id, current_event_id)` references `call_events (call_id, event_id)`. |

`call_events` preserves distinct events, even ones that did not change the call. `calls` keeps one row per call so a lookup doesn't need to sort its history. It copies the winning status and timestamp for use in the conditional update. Metadata stays in `call_events` and is looked up through the foreign key.

## Deduplication, ordering, and concurrency

In one database transaction:

1. Insert the event with `ON CONFLICT (call_id, event_id) DO NOTHING RETURNING event_id`. If PostgreSQL returns no row, skip the call update. The database constraint handles concurrent retries without a separate existence check.
2. For a newly inserted event, insert the call row if it is missing. Otherwise, use a conditional upsert (`ON CONFLICT ... DO UPDATE ... WHERE ...`) to replace the row only if the incoming event wins the comparison below. Compare against the current row in PostgreSQL, not an earlier read in Python.
3. Commit before returning `200`. If the event insert committed on its own and the state update failed, a retry would see a duplicate and skip the missing update. One transaction prevents this. A new event that loses the comparison still commits to history.

Compare events for the same call in this order:

1. **Lifecycle stage.** `initiated` < `ringing` < `in-progress` < terminal. `completed` and `failed` share the terminal rank.
2. **Event timestamp.** At equal rank, the later instant wins. This also resolves conflicting terminal events with different timestamps.
3. **Event ID.** At equal rank and timestamp, the lexicographically larger ID wins (PostgreSQL `C` collation). The ID is a deterministic tie-breaker, not evidence that the event happened later.

For example, if `completed` arrives before `in-progress`, keep `completed` even if `in-progress` has a later timestamp. Save both distinct events. A retry of either event creates no additional row.

## Implementation and test plan

- Keep FastAPI request validation and HTTP responses separate from the PostgreSQL queries. Use synchronous Psycopg 3 and explicit SQL so the transaction and conditional upsert are visible in one place. Keep the ordering rule in the write path rather than implementing a second version in the HTTP layer.
- Add an initial SQL schema and a Docker Compose setup for the app and PostgreSQL. The intended local startup command is `docker compose up --build`. Document setup and sample requests in the README once implemented.
- Test against PostgreSQL: replay the same event; reuse an event ID on a different call; send conflicting lifecycle stages in both arrival orders; and verify that equal-rank events are resolved by timestamp, then event ID. These tests should exercise the real constraints and the conditional upsert.

## Known gap and next improvement

The local service will accept unsigned sample webhooks. Before exposing it publicly, verify provider signatures against the raw request body so an unauthenticated sender cannot manufacture call status updates.
