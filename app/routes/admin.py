"""Admin surface (FR-29..FR-33). Separate from the customer API and
restricted to users with is_admin=True. All actions are audited."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.beneficiary import Beneficiary
from app.models.split_execution import SplitExecution
from app.models.split_rule import SplitRule
from app.models.transaction import Transaction
from app.models.user import User
from app.models.wallet import Wallet
from app.schemas.admin import AdminProfileUpdate, TestPayinRequest
from app.security.crypto import decrypt_value, mask_account_number
from app.security.dependencies import require_admin
from app.services.audit_service import log_action
from app.services.split_engine import (
    SplitExecutionError,
    record_salary_payin,
)

router = APIRouter(prefix="/admin", tags=["Admin"])


def _eligible_for_payin(user: User) -> tuple[bool, str]:
    if user.kyc_status != "approved":
        return False, "KYC not approved"
    if user.salary_account_status != "active":
        return False, "Salary account not provisioned"
    return True, "Eligible"


@router.get("/overview")
def admin_overview(
    admin: User = Depends(require_admin), db: Session = Depends(get_db)
):
    total_users = db.scalar(select(func.count(User.id))) or 0
    verified = db.scalar(
        select(func.count(User.id)).where(User.kyc_status == "approved")
    ) or 0
    total_salary = db.scalar(
        select(func.coalesce(func.sum(Transaction.amount_kobo), 0)).where(
            Transaction.transaction_type == "salary_received",
            Transaction.status == "successful",
        )
    ) or 0
    return {
        "total_registered_users": int(total_users),
        "verified_users": int(verified),
        "unverified_users": int(total_users - verified),
        "total_confirmed_salary_kobo": int(total_salary),
    }


@router.get("/users")
def admin_list_users(
    search: str | None = None,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    query = select(User).order_by(User.id)
    if search:
        like = f"%{search}%"
        query = query.where(
            (User.email.like(like))
            | (User.first_name.like(like))
            | (User.last_name.like(like))
        )
    users = db.scalars(query.limit(100)).all()
    return [
        {
            "id": u.id,
            "full_name": u.full_name,
            "email": u.email,
            "kyc_status": u.kyc_status,
            "kyc_tier": u.kyc_tier,
            "salary_account_status": u.salary_account_status,
            "salary_balance_kobo": u.salary_balance_kobo,
            "payin_eligible": _eligible_for_payin(u)[0],
            "payin_eligibility_reason": _eligible_for_payin(u)[1],
            "created_at": u.created_at.isoformat(),
        }
        for u in users
    ]


@router.get("/users/{user_id}")
def admin_user_detail(
    user_id: int,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    wallets = db.scalars(select(Wallet).where(Wallet.user_id == user.id)).all()
    beneficiaries = db.scalars(
        select(Beneficiary).where(Beneficiary.user_id == user.id)
    ).all()
    rules = db.scalars(select(SplitRule).where(SplitRule.user_id == user.id)).all()
    executions = db.scalars(
        select(SplitExecution)
        .where(SplitExecution.user_id == user.id)
        .order_by(SplitExecution.created_at.desc())
        .limit(20)
    ).all()
    transactions = db.scalars(
        select(Transaction)
        .where(Transaction.user_id == user.id)
        .order_by(Transaction.created_at.desc())
        .limit(50)
    ).all()
    return {
        "user": {
            "id": user.id,
            "full_name": user.full_name,
            "email": user.email,
            "phone_number": user.phone_number,
            "country_code": user.country_code,
            "email_verified": user.email_verified,
            "kyc_status": user.kyc_status,
            "kyc_tier": user.kyc_tier,
            "salary_account_number": user.salary_account_number,
            "salary_bank_name": user.salary_bank_name,
            "salary_account_status": user.salary_account_status,
            "salary_balance_kobo": user.salary_balance_kobo,
        },
        "wallets": [
            {"id": w.id, "name": w.name, "category": w.category,
             "balance_kobo": w.balance_kobo,
             "target_amount_kobo": w.target_amount_kobo}
            for w in wallets
        ],
        "beneficiaries": [
            {
                "id": b.id, "name": b.name, "category": b.category,
                "bank_name": b.bank_name,
                "account_number_masked": mask_account_number(
                    decrypt_value(b.account_number_encrypted)
                ),
            }
            for b in beneficiaries
        ],
        "split_rules": [
            {"id": r.id, "name": r.name, "rule_type": r.rule_type,
             "amount_kobo": r.amount_kobo,
             "percentage": str(r.percentage) if r.percentage is not None else None,
             "priority": r.priority, "status": r.status,
             "beneficiary_id": r.beneficiary_id, "wallet_id": r.wallet_id}
            for r in rules
        ],
        "executions": [
            {"id": e.id, "reference": e.reference, "trigger_type": e.trigger_type,
             "status": e.status, "salary_amount_kobo": e.salary_amount_kobo,
             "total_allocated_kobo": e.total_allocated_kobo,
             "remaining_kobo": e.remaining_kobo,
             "created_at": e.created_at.isoformat()}
            for e in executions
        ],
        "transactions": [
            {"id": t.id, "reference": t.reference, "type": t.transaction_type,
             "amount_kobo": t.amount_kobo, "status": t.status,
             "provider_reference": t.provider_reference,
             "created_at": t.created_at.isoformat()}
            for t in transactions
        ],
    }


@router.get("/salary-transactions")
def admin_salary_transactions(
    user_id: int | None = None,
    txn_status: str | None = None,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    query = select(Transaction).where(
        Transaction.transaction_type == "salary_received"
    )
    if user_id is not None:
        query = query.where(Transaction.user_id == user_id)
    if txn_status:
        query = query.where(Transaction.status == txn_status)
    rows = db.scalars(
        query.order_by(Transaction.created_at.desc()).limit(100)
    ).all()
    return [
        {"id": t.id, "user_id": t.user_id, "reference": t.reference,
         "amount_kobo": t.amount_kobo, "status": t.status,
         "provider_reference": t.provider_reference,
         "created_at": t.created_at.isoformat()}
        for t in rows
    ]


@router.post("/users/{user_id}/test-payin")
def admin_test_payin(
    user_id: int,
    data: TestPayinRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Admin-initiated salary pay-in for a verified user with an active
    salary account. Runs the same production pay-in + split path."""
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    eligible, reason = _eligible_for_payin(user)
    if not eligible:
        raise HTTPException(
            status_code=422,
            detail=f"User is not eligible for a salary pay-in: {reason}",
        )
    try:
        txn, execution = record_salary_payin(
            db, user,
            amount_kobo=data.amount_kobo,
            provider_reference=f"admin-test-{uuid.uuid4().hex}",
            source="admin_test",
            initiated_by_admin_id=admin.id,
            idempotency_key=data.idempotency_key,
        )
    except SplitExecutionError as error:
        raise HTTPException(status_code=error.status_code, detail=error.message)
    log_action(
        db, action="admin.test_payin", admin_id=admin.id, user_id=user.id,
        resource_type="transaction", resource_id=txn.id,
        details={"amount_kobo": data.amount_kobo,
                 "execution_id": execution.id if execution else None},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {
        "message": "Test pay-in recorded and split executed",
        "transaction_id": txn.id,
        "transaction_reference": txn.reference,
        "execution_id": execution.id if execution else None,
        "execution_status": execution.status if execution else None,
    }


@router.get("/runs")
def admin_runs(
    admin: User = Depends(require_admin), db: Session = Depends(get_db)
):
    runs = db.scalars(
        select(SplitExecution)
        .where(SplitExecution.trigger_type == "admin_test")
        .order_by(SplitExecution.created_at.desc())
        .limit(50)
    ).all()
    return [
        {"id": e.id, "user_id": e.user_id, "reference": e.reference,
         "status": e.status, "salary_amount_kobo": e.salary_amount_kobo,
         "total_allocated_kobo": e.total_allocated_kobo,
         "remaining_kobo": e.remaining_kobo,
         "initiated_by_admin_id": e.initiated_by_admin_id,
         "created_at": e.created_at.isoformat()}
        for e in runs
    ]


@router.patch("/profile")
def admin_update_profile(
    data: AdminProfileUpdate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(admin, field, value)
    log_action(db, action="admin.profile_updated", admin_id=admin.id)
    db.commit()
    db.refresh(admin)
    return {
        "id": admin.id,
        "first_name": admin.first_name,
        "last_name": admin.last_name,
        "phone_number": admin.phone_number,
        "email": admin.email,
    }
