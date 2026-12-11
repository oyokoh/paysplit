"""Salary collection account provisioning (FR-07)."""

import logging

from sqlalchemy.orm import Session

from app.models.user import User
from app.services.paystack_service import get_payment_provider

logger = logging.getLogger("paysplit.accounts")


def provision_salary_account(db: Session, user: User) -> User:
    """Provision the dedicated collection account after KYC approval.

    Idempotent: an already-active account is returned unchanged.
    """
    if user.salary_account_status == "active" and user.salary_account_number:
        return user

    provider = get_payment_provider()
    try:
        result = provider.create_dedicated_account(
            email=user.email, name=user.full_name
        )
    except Exception:
        logger.exception("salary account provisioning failed user_id=%s", user.id)
        user.salary_account_status = "failed"
        db.flush()
        return user

    user.salary_account_number = result.account_number
    user.salary_bank_name = result.bank_name
    user.salary_bank_code = result.bank_code
    user.salary_account_provider = result.provider
    user.salary_account_status = "active"
    db.flush()
    logger.info(
        "salary account provisioned user_id=%s provider=%s",
        user.id, result.provider,
    )
    return user
