from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.split_rule import SplitRule
from app.models.user import User
from app.security.dependencies import get_current_user
from app.schemas.split_calculation import SplitCalculationRequest
from app.services.split_calculator import calculate_splits
from app.services.transaction_service import record_split_simulation


router = APIRouter(
    prefix="/splits",
    tags=["Salary Splitting"]
)


@router.post("/calculate")
def calculate_salary_split(
    data: SplitCalculationRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    rules = db.scalars(
        select(SplitRule).where(
            SplitRule.user_id == current_user.id,
            SplitRule.is_active.is_(True)
        )
    ).all()

    try:
        return calculate_splits(data.salary_kobo, rules)

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error)
        )


@router.post("/simulate")
def simulate_salary_split(
    data: SplitCalculationRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    rules = db.scalars(
        select(SplitRule).where(
            SplitRule.user_id == current_user.id,
            SplitRule.is_active.is_(True)
        )
    ).all()

    try:
        calculation = calculate_splits(data.salary_kobo, rules)

        transactions = record_split_simulation(
            db,
            current_user.id,
            calculation
        )

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error)
        )

    return {
        "message": "Salary split simulation recorded",
        "calculation": calculation,
        "transactions": [
            {
                "id": transaction.id,
                "amount_kobo": transaction.amount_kobo,
                "reference": transaction.reference,
                "status": transaction.status
            }
            for transaction in transactions
        ]
    }