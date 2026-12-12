import os

from fastapi import FastAPI, HTTPException

from app.models import CallId, CallState, WebhookEvent, WebhookReceipt
from app.repository import CallRepository

DEFAULT_DATABASE_URL = "postgresql://bolna:bolna@127.0.0.1:5433/bolna"


def create_app(database_url: str | None = None) -> FastAPI:
    if database_url is None:
        database_url = os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)
    repository = CallRepository(database_url)
    api = FastAPI(title="Bolna Call Status")

    @api.post("/webhooks/call-events")
    def receive_event(event: WebhookEvent) -> WebhookReceipt:
        repository.record_event(event)
        return WebhookReceipt()

    @api.get("/calls/{call_id}", responses={404: {"description": "Call not found"}})
    def get_call(call_id: CallId) -> CallState:
        state = repository.get_call(call_id)
        if state is None:
            raise HTTPException(status_code=404, detail="Call not found")
        return state

    return api


app = create_app()
