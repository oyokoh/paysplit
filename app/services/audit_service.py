"""Audit logging for sensitive actions (FR-26, FR-29)."""

import logging

from sqlalchemy.orm import Session

from app.models.platform import AuditLog

logger = logging.getLogger("paysplit.audit")


def log_action(
    db: Session,
    *,
    action: str,
    user_id: int | None = None,
    admin_id: int | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    details: dict | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> None:
    entry = AuditLog(
        user_id=user_id,
        admin_id=admin_id,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id is not None else None,
        details=details,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.add(entry)
    logger.info(
        "audit action=%s user_id=%s admin_id=%s resource=%s:%s",
        action, user_id, admin_id, resource_type, resource_id,
    )
