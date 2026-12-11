from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.beneficiary import Beneficiary
from app.models.user import User
from app.schemas.beneficiary import (
    BeneficiaryCreate,
    BeneficiaryResponse
)
from app.security.dependencies import get_current_user


router = APIRouter(
    prefix="/beneficiaries",
    tags=["Beneficiaries"]
)


@router.post(
    "/",
    response_model=BeneficiaryResponse,
    status_code=status.HTTP_201_CREATED
)
def create_beneficiary(
    data: BeneficiaryCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    beneficiary = Beneficiary(
        user_id=current_user.id,
        name=data.name,
        account_number=data.account_number,
        bank_name=data.bank_name,
        bank_code=data.bank_code
    )

    db.add(beneficiary)
    db.commit()
    db.refresh(beneficiary)

    return beneficiary


@router.get("/", response_model=list[BeneficiaryResponse])
def get_beneficiaries(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    return db.scalars(
        select(Beneficiary).where(
            Beneficiary.user_id == current_user.id
        )
    ).all()


@router.delete("/{beneficiary_id}")
def delete_beneficiary(
    beneficiary_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    beneficiary = db.scalar(
        select(Beneficiary).where(
            Beneficiary.id == beneficiary_id,
            Beneficiary.user_id == current_user.id
        )
    )

    if not beneficiary:
        raise HTTPException(
            status_code=404,
            detail="Beneficiary not found"
        )

    db.delete(beneficiary)
    db.commit()

    return {"message": "Beneficiary deleted successfully"}