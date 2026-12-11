from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.split_rule import SplitRule
from app.models.beneficiary import Beneficiary
from app.models.wallet import Wallet
from app.models.user import User
from app.schemas.split_rule import (
    SplitRuleCreate,
    SplitRuleResponse
)
from app.security.dependencies import get_current_user


router = APIRouter(
    prefix="/split-rules",
    tags=["Split Rules"]
)


@router.post(
    "/",
    response_model=SplitRuleResponse,
    status_code=status.HTTP_201_CREATED
)
def create_split_rule(
    data: SplitRuleCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if data.beneficiary_id is not None:
        beneficiary = db.scalar(
            select(Beneficiary).where(
                Beneficiary.id == data.beneficiary_id,
                Beneficiary.user_id == current_user.id
            )
        )

        if not beneficiary:
            raise HTTPException(
                status_code=404,
                detail="Beneficiary not found"
            )

    if data.wallet_id is not None:
        wallet = db.scalar(
            select(Wallet).where(
                Wallet.id == data.wallet_id,
                Wallet.user_id == current_user.id
            )
        )

        if not wallet:
            raise HTTPException(
                status_code=404,
                detail="Wallet not found"
            )

    rule = SplitRule(
        user_id=current_user.id,
        name=data.name,
        rule_type=data.rule_type,
        amount_kobo=data.amount_kobo,
        percentage=data.percentage,
        beneficiary_id=data.beneficiary_id,
        wallet_id=data.wallet_id,
        is_active=True
    )

    db.add(rule)
    db.commit()
    db.refresh(rule)

    return rule


@router.get(
    "/",
    response_model=list[SplitRuleResponse]
)
def get_split_rules(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    return db.scalars(
        select(SplitRule).where(
            SplitRule.user_id == current_user.id
        )
    ).all()


@router.delete("/{rule_id}")
def delete_split_rule(
    rule_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    rule = db.scalar(
        select(SplitRule).where(
            SplitRule.id == rule_id,
            SplitRule.user_id == current_user.id
        )
    )

    if not rule:
        raise HTTPException(
            status_code=404,
            detail="Split rule not found"
        )

    db.delete(rule)
    db.commit()

    return {
        "message": "Split rule deleted successfully"
    }