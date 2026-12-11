"""Provider webhooks.

Paystack events are verified with HMAC-SHA512 over the raw body and
processed idempotently: each provider event id is recorded once, so
duplicate/delayed deliveries can never double-credit or double-split.
"""

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.platform import WebhookEvent
from app.models.user import User
from app.services.paystack_service import verify_webhook_signature
from app.services.split_engine import record_salary_payin

logger = logging.getLogger("paysplit.webhooks")

router = APIRouter(prefix="/webhooks", tags=["Webhooks"])


@router.post("/paystack")
async def paystack_webhook(
    request: Request,
    x_paystack_signature: str | None = Header(default=None),
    db: Session = Depends(get_db),
):
    raw_body = await request.body()
    if not verify_webhook_signature(raw_body, x_paystack_signature):
        return {"status": "rejected", "reason": "invalid signature"}

    try:
        payload = await request.json()
    except Exception:
        return {"status": "rejected", "reason": "invalid json"}

    event_id = str(payload.get("id") or payload.get("reference") or "")
    event_type = str(payload.get("event") or "unknown")
    if not event_id:
        return {"status": "rejected", "reason": "missing event id"}

    # Idempotency: process each provider event exactly once.
    existing = db.scalar(
        select(WebhookEvent).where(WebhookEvent.provider_event_id == event_id)
    )
    if existing is not None:
        return {"status": "duplicate", "event_id": event_id}

    webhook = WebhookEvent(
        provider="paystack",
        provider_event_id=event_id,
        event_type=event_type,
        payload=payload,
    )
    db.add(webhook)
    db.flush()

    if event_type == "charge.success":
        data = payload.get("data", {})
        amount_kobo = int(data.get("amount") or 0)
        account_number = str(data.get("account_number") or "")
        provider_reference = str(data.get("reference") or event_id)
        user = db.scalar(
            select(User).where(User.salary_account_number == account_number)
        ) if account_number else None
        if user is not None and amount_kobo > 0:
            record_salary_payin(
                db, user,
                amount_kobo=amount_kobo,
                provider_reference=provider_reference,
                source="paystack_webhook",
            )
        else:
            logger.warning(
                "paystack charge.success for unknown account=%s amount=%s",
                account_number, amount_kobo,
            )
    else:
        # transfer.success / transfer.failed / transfer.reversed and other
        # events are acknowledged; transfer outcomes are reconciled via
        # the reconcile endpoint and provider verification.
        logger.info("paystack event acknowledged type=%s id=%s", event_type, event_id)

    webhook.processed_at = datetime.now(timezone.utc)
    db.commit()
    return {"status": "processed", "event_id": event_id}
