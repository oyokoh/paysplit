import calendar
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.split_execution import SplitExecution
from app.models.transaction import Transaction
from app.models.user import User
from app.models.wallet import Wallet
from app.security.dependencies import require_email_verified

router = APIRouter(prefix="/dashboard", tags=["Dashboard"])


def next_expected_salary_date(expected_day: int | None) -> str | None:
    """Next date with the given day-of-month (clamped to month end).
    This is an estimate only; it never triggers a split (FR-08)."""
    if expected_day is None:
        return None
    today = date.today()
    year, month = today.year, today.month
    for _ in range(3):
        last_day = calendar.monthrange(year, month)[1]
        candidate = date(year, month, min(expected_day, last_day))
        if candidate >= today:
            return candidate.isoformat()
        month += 1
        if month > 12:
            month, year = 1, year + 1
    return None


@router.get("")
def get_dashboard(
    current_user: User = Depends(require_email_verified),
    db: Session = Depends(get_db),
):
    thirty_days_ago = datetime.now(timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    from datetime import timedelta

    thirty_days_ago = thirty_days_ago - timedelta(days=30)

    salary_received_30d = db.scalar(
        select(func.coalesce(func.sum(Transaction.amount_kobo), 0)).where(
            Transaction.user_id == current_user.id,
            Transaction.transaction_type == "salary_received",
            Transaction.status == "successful",
            Transaction.created_at >= thirty_days_ago,
        )
    ) or 0
    total_allocated = db.scalar(
        select(func.coalesce(func.sum(Transaction.amount_kobo), 0)).where(
            Transaction.user_id == current_user.id,
            Transaction.transaction_type.in_(
                ["wallet_allocation", "beneficiary_transfer"]
            ),
            Transaction.status == "successful",
        )
    ) or 0
    wallets = db.scalars(
        select(Wallet).where(Wallet.user_id == current_user.id)
    ).all()
    recent_executions = db.scalars(
        select(SplitExecution)
        .where(SplitExecution.user_id == current_user.id)
        .order_by(SplitExecution.created_at.desc())
        .limit(5)
    ).all()
    recent_transactions = db.scalars(
        select(Transaction)
        .where(Transaction.user_id == current_user.id)
        .order_by(Transaction.created_at.desc())
        .limit(10)
    ).all()

    prompts = []
    if not current_user.country_code or not current_user.phone_number:
        prompts.append("Complete your profile (country and phone number).")
    if current_user.kyc_status != "approved":
        prompts.append("Complete identity verification (KYC) to unlock splits.")
    if current_user.salary_account_status != "active":
        prompts.append("Your salary account will be provisioned after KYC approval.")
    if current_user.expected_salary_day is None:
        prompts.append("Set your expected salary date.")

    return {
        "salary_account": {
            "account_number": current_user.salary_account_number,
            "bank_name": current_user.salary_bank_name,
            "bank_code": current_user.salary_bank_code,
            "status": current_user.salary_account_status,
            "balance_kobo": current_user.salary_balance_kobo,
        },
        "salary_received_last_30_days_kobo": int(salary_received_30d),
        "total_allocated_kobo": int(total_allocated),
        "total_wallet_balance_kobo": sum(w.balance_kobo for w in wallets),
        "next_expected_salary_date": next_expected_salary_date(
            current_user.expected_salary_day
        ),
        "next_expected_split_date": next_expected_salary_date(
            current_user.expected_salary_day
        ),
        "wallets": [
            {"id": w.id, "name": w.name, "category": w.category,
             "balance_kobo": w.balance_kobo,
             "target_amount_kobo": w.target_amount_kobo}
            for w in wallets
        ],
        "recent_executions": [
            {"id": e.id, "reference": e.reference, "status": e.status,
             "salary_amount_kobo": e.salary_amount_kobo,
             "total_allocated_kobo": e.total_allocated_kobo,
             "remaining_kobo": e.remaining_kobo,
             "created_at": e.created_at.isoformat()}
            for e in recent_executions
        ],
        "recent_transactions": [
            {"id": t.id, "reference": t.reference, "type": t.transaction_type,
             "amount_kobo": t.amount_kobo, "status": t.status,
             "created_at": t.created_at.isoformat()}
            for t in recent_transactions
        ],
        "onboarding_prompts": prompts,
        "can_run_now": current_user.salary_balance_kobo > 0
        and current_user.kyc_status == "approved"
        and current_user.salary_account_status == "active",
    }
