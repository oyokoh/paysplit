
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.wallet import Wallet
from app.models.user import User
from app.schemas.wallet import WalletCreate, WalletResponse
from app.security.dependencies import get_current_user


router = APIRouter(prefix="/wallets", tags=["Wallets"])


@router.post("/", response_model=WalletResponse, status_code=status.HTTP_201_CREATED)
def create_wallet(
    data: WalletCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    existing_wallet = db.scalar(
        select(Wallet).where(Wallet.user_id == current_user.id)
    )

    if existing_wallet:
        raise HTTPException(
            status_code=409,
            detail="Wallet already exists"
        )

    wallet = Wallet(
        user_id=current_user.id,
        name=data.name,
        balance=0,
        currency="NGN"
    )

    db.add(wallet)
    db.commit()
    db.refresh(wallet)

    return wallet


@router.get("/", response_model=WalletResponse)
def get_wallet(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    wallet = db.scalar(
        select(Wallet).where(Wallet.user_id == current_user.id)
    )

    if not wallet:
        raise HTTPException(
            status_code=404,
            detail="Wallet not found"
        )

    return wallet
