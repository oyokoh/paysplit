from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.beneficiary import Beneficiary
from app.models.split_rule import SplitRule
from app.models.user import User
from app.models.wallet import Wallet
from app.schemas.split_rule import (
    SplitRuleCreate,
    SplitRuleResponse,
    SplitRuleUpdate,
)
from app.security.dependencies import require_email_verified
from app.services.audit_service import log_action

router = APIRouter(prefix="/split-rules", tags=["Split Rules"])


def _get_owned(db: Session, user_id: int, rule_id: int) -> SplitRule:
    rule = db.scalar(
        select(SplitRule).where(
            SplitRule.id == rule_id, SplitRule.user_id == user_id
        )
    )
    if rule is None:
        raise HTTPException(status_code=404, detail="Split rule not found")
    return rule


def _validate_destination(db: Session, user_id: int, data) -> None:
    if data.beneficiary_id is not None:
        beneficiary = db.scalar(
            select(Beneficiary).where(
                Beneficiary.id == data.beneficiary_id,
                Beneficiary.user_id == user_id,
            )
        )
        if beneficiary is None:
            raise HTTPException(status_code=404, detail="Beneficiary not found")
    if data.wallet_id is not None:
        wallet = db.scalar(
            select(Wallet).where(
                Wallet.id == data.wallet_id, Wallet.user_id == user_id
            )
        )
        if wallet is None:
            raise HTTPException(status_code=404, detail="Wallet not found")


def _check_one_rule_per_destination(
    db: Session, user_id: int, rule: SplitRule, exclude_id: int | None = None
) -> None:
    """Each Wallet/Beneficiary may have at most one rule (FR-14)."""
    query = select(SplitRule).where(SplitRule.user_id == user_id)
    if rule.beneficiary_id is not None:
        query = query.where(SplitRule.beneficiary_id == rule.beneficiary_id)
    if rule.wallet_id is not None:
        query = query.where(SplitRule.wallet_id == rule.wallet_id)
    if exclude_id is not None:
        query = query.where(SplitRule.id != exclude_id)
    if db.scalar(query) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This destination already has a split rule. "
                "Reconfigure the existing rule instead of creating another one."
            ),
        )


def _check_activation_eligibility(user: User) -> None:
    """Activating a rule is a restricted financial action (FR-06)."""
    if not user.email_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Email verification required before activating split rules",
        )
    if user.kyc_status != "approved":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Identity verification (KYC) must be approved before activating "
                "split rules. You can save rules as drafts meanwhile."
            ),
        )


@router.post("/", response_model=SplitRuleResponse, status_code=status.HTTP_201_CREATED)
def create_split_rule(
    data: SplitRuleCreate,
    current_user: User = Depends(require_email_verified),
    db: Session = Depends(get_db),
):
    _validate_destination(db, current_user.id, data)
    if data.status == "active":
        _check_activation_eligibility(current_user)

    rule = SplitRule(
        user_id=current_user.id,
        name=data.name,
        rule_type=data.rule_type,
        amount_kobo=data.amount_kobo,
        percentage=data.percentage,
        beneficiary_id=data.beneficiary_id,
        wallet_id=data.wallet_id,
        priority=data.priority,
        status=data.status,
        is_active=data.status == "active",
    )
    _check_one_rule_per_destination(db, current_user.id, rule)
    db.add(rule)
    db.flush()
    log_action(db, action="split_rule.created", user_id=current_user.id,
               resource_type="split_rule", resource_id=rule.id,
               details={"status": rule.status})
    db.commit()
    db.refresh(rule)
    return rule


@router.get("/", response_model=list[SplitRuleResponse])
def list_split_rules(
    rule_status: str | None = None,
    current_user: User = Depends(require_email_verified),
    db: Session = Depends(get_db),
):
    query = select(SplitRule).where(SplitRule.user_id == current_user.id)
    if rule_status:
        query = query.where(SplitRule.status == rule_status)
    return db.scalars(
        query.order_by(SplitRule.priority, SplitRule.created_at)
    ).all()


@router.get("/{rule_id}", response_model=SplitRuleResponse)
def get_split_rule(
    rule_id: int,
    current_user: User = Depends(require_email_verified),
    db: Session = Depends(get_db),
):
    return _get_owned(db, current_user.id, rule_id)


@router.patch("/{rule_id}", response_model=SplitRuleResponse)
def update_split_rule(
    rule_id: int,
    data: SplitRuleUpdate,
    current_user: User = Depends(require_email_verified),
    db: Session = Depends(get_db),
):
    rule = _get_owned(db, current_user.id, rule_id)
    updates = data.model_dump(exclude_unset=True)

    if updates.get("status") == "active":
        _check_activation_eligibility(current_user)

    # Keep rule_type/value consistent when partially updated.
    new_type = updates.get("rule_type") or rule.rule_type
    if new_type == "fixed":
        if updates.get("amount_kobo") is None and rule.rule_type != "fixed":
            raise HTTPException(status_code=422, detail="Fixed rules require amount_kobo")
        updates["percentage"] = None
    else:
        if updates.get("percentage") is None and rule.rule_type != "percentage":
            raise HTTPException(status_code=422, detail="Percentage rules require percentage")
        updates["amount_kobo"] = None

    for field, value in updates.items():
        setattr(rule, field, value)
    if "status" in updates:
        rule.is_active = rule.status == "active"

    log_action(db, action="split_rule.updated", user_id=current_user.id,
               resource_type="split_rule", resource_id=rule.id)
    db.commit()
    db.refresh(rule)
    return rule


@router.delete("/{rule_id}")
def delete_split_rule(
    rule_id: int,
    current_user: User = Depends(require_email_verified),
    db: Session = Depends(get_db),
):
    rule = _get_owned(db, current_user.id, rule_id)
    # Historical executions/transactions are preserved (FR-17).
    log_action(db, action="split_rule.deleted", user_id=current_user.id,
               resource_type="split_rule", resource_id=rule.id)
    db.delete(rule)
    db.commit()
    return {"message": "Split rule deleted successfully"}
