"""Step 9 webhook receiver; automatic event processing is added in step 18."""

import json
from typing import Annotated, Literal, cast
from uuid import UUID

from fastapi import APIRouter, Header, Request, Response
from pydantic import BaseModel

from app.api.dependencies import Database
from app.core.config import Settings
from app.core.errors import AppError
from app.services.webhook_events import process_event
from app.services.webhooks import verify_github_signature

router = APIRouter(prefix="/webhooks", tags=["webhooks"])
MAX_BODY_BYTES = 25 * 1024 * 1024


class WebhookResponse(BaseModel):
    status: Literal["ok", "ignored"]
    event: str
    delivery_id: UUID


@router.post("/github", response_model=WebhookResponse, responses={202: {"model": WebhookResponse}})
async def github_webhook(
    request: Request,
    response: Response,
    db: Database,
    delivery_id: Annotated[UUID, Header(alias="X-GitHub-Delivery")],
    event: Annotated[str, Header(alias="X-GitHub-Event", pattern=r"^[a-z_]{1,64}$")],
    signature: Annotated[str | None, Header(alias="X-Hub-Signature-256")] = None,
) -> WebhookResponse:
    settings = cast(Settings, request.app.state.settings)
    settings.require_webhook_settings()
    assert settings.github_webhook_secret is not None

    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_BODY_BYTES:
            raise AppError(
                "Webhook payload is too large.", status_code=413, code="payload_too_large"
            )
        body.extend(chunk)
    verify_github_signature(bytes(body), signature, settings.github_webhook_secret)

    try:
        payload = json.loads(body)
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise AppError("Webhook payload must be valid JSON.", code="invalid_payload") from None
    if not isinstance(payload, dict):
        raise AppError("Webhook payload must be a JSON object.", code="invalid_payload")

    # Do not acknowledge PR events as scheduled work before the durable dispatcher exists.
    # No user-controlled payload fields or signatures are written to logs.
    if event == "ping":
        return WebhookResponse(status="ok", event=event, delivery_id=delivery_id)
    if event in {"pull_request", "installation", "installation_repositories"} and isinstance(
        payload.get("installation"), dict
    ):
        await process_event(db, settings, str(delivery_id), event, payload)
        return WebhookResponse(status="ok", event=event, delivery_id=delivery_id)
    response.status_code = 202
    return WebhookResponse(status="ignored", event=event, delivery_id=delivery_id)
