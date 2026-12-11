from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.transaction import Transaction
from app.models.user import User
from app.models.wallet import Wallet
from app.schemas.wallet import (
    TransferToSalaryRequest,
    WalletCreate,
    WalletResponse,
    WalletUpdate,
)
from app.security.dependencies import require_email_verified, require_financial_eligibility
from app.services import ledger_service
from app.services.audit_service import log_action

router = APIRouter(prefix="/wallets", tags=["Wallets"])


def _wallet_totals(db: Session, wallet_id: int) -> tuple[int, int]:
    allocated = db.scalar(
        select(func.coalesce(func.sum(Transaction.amount_kobo), 0)).where(
            Transaction.wallet_id == wallet_id,
            Transaction.transaction_type == "wallet_allocation",
            Transaction.status == "successful",
        )
    ) or 0
    moved = db.scalar(
        select(func.coalesce(func.sum(Transaction.amount_kobo), 0)).where(
            Transaction.wallet_id == wallet_id,
            Transaction.transaction_type == "wallet_to_salary",
            Transaction.status == "successful",
        )
    ) or 0
    return int(allocated), int(moved)


def _to_response(db: Session, wallet: Wallet) -> WalletResponse:
    allocated, moved = _wallet_totals(db, wallet.id)
    progress = None
    if wallet.target_amount_kobo:
        progress = round(wallet.balance_kobo / wallet.target_amount_kobo * 100, 2)
    return WalletResponse(
        id=wallet.id,
        name=wallet.name,
        category=wallet.category,
        description=wallet.description,
        balance_kobo=wallet.balance_kobo,
        target_amount_kobo=wallet.target_amount_kobo,
        target_progress_percent=progress,
        total_allocated_kobo=allocated,
        total_moved_to_salary_kobo=moved,
        currency=wallet.currency,
        is_active=wallet.is_active,
        created_at=wallet.created_at,
    )


def _get_owned_wallet(db: Session, user_id: int, wallet_id: int) -> Wallet:
    wallet = db.scalar(
        select(Wallet).where(Wallet.id == wallet_id, Wallet.user_id == user_id)
    )
    if wallet is None:
        raise HTTPException(status_code=404, detail="Wallet not found")
    return wallet


@router.post("/", response_model=WalletResponse, status_code=status.HTTP_201_CREATED)
def create_wallet(
    data: WalletCreate,
    current_user: User = Depends(require_email_verified),
    db: Session = Depends(get_db),
):
    wallet = Wallet(
        user_id=current_user.id,
        name=data.name,
        category=data.category,
        description=data.description,
        target_amount_kobo=data.target_amount_kobo,
        balance_kobo=0,
    )
    db.add(wallet)
    db.flush()
    log_action(db, action="wallet.created", user_id=current_user.id,
               resource_type="wallet", resource_id=wallet.id)
    db.commit()
    db.refresh(wallet)
    return _to_response(db, wallet)


@router.get("/", response_model=list[WalletResponse])
def list_wallets(
    current_user: User = Depends(require_email_verified),
    db: Session = Depends(get_db),
):
    wallets = db.scalars(
        select(Wallet).where(Wallet.user_id == current_user.id).order_by(Wallet.id)
    ).all()
    return [_to_response(db, w) for w in wallets]


@router.get("/{wallet_id}", response_model=WalletResponse)
def get_wallet(
    wallet_id: int,
    current_user: User = Depends(require_email_verified),
    db: Session = Depends(get_db),
):
    return _to_response(db, _get_owned_wallet(db, current_user.id, wallet_id))


@router.patch("/{wallet_id}", response_model=WalletResponse)
def update_wallet(
    wallet_id: int,
    data: WalletUpdate,
    current_user: User = Depends(require_email_verified),
    db: Session = Depends(get_db),
):
    wallet = _get_owned_wallet(db, current_user.id, wallet_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(wallet, field, value)
    log_action(db, action="wallet.updated", user_id=current_user.id,
               resource_type="wallet", resource_id=wallet.id)
    db.commit()
    db.refresh(wallet)
    return _to_response(db, wallet)


@router.delete("/{wallet_id}")
def delete_wallet(
    wallet_id: int,
    current_user: User = Depends(require_email_verified),
    db: Session = Depends(get_db),
):
    wallet = _get_owned_wallet(db, current_user.id, wallet_id)
    pending = db.scalar(
        select(func.count(Transaction.id)).where(
            Transaction.wallet_id == wallet.id, Transaction.status == "pending"
        )
    ) or 0
    if wallet.balance_kobo != 0 or pending:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Wallet cannot be deleted while it has a non-zero balance or "
                "pending transactions. Move funds back to your salary account first."
            ),
        )
    log_action(db, action="wallet.deleted", user_id=current_user.id,
               resource_type="wallet", resource_id=wallet.id)
    db.delete(wallet)
    db.commit()
    return {"message": "Wallet deleted successfully"}


@router.post("/{wallet_id}/transfer-to-salary")
def transfer_to_salary(
    wallet_id: int,
    data: TransferToSalaryRequest,
    current_user: User = Depends(require_financial_eligibility),
    db: Session = Depends(get_db),
):
    """Internal movement wallet -> salary account (FR-11). Idempotent via
    idempotency_key; duplicate requests never move funds twice."""
    wallet = _get_owned_wallet(db, current_user.id, wallet_id)

    if data.idempotency_key:
        existing = db.scalar(
            select(Transaction).where(
                Transaction.idempotency_key == data.idempotency_key
            )
        )
        if existing:
            return {
                "message": "Transfer already processed",
                "transaction_id": existing.id,
                "reference": existing.reference,
                "status": existing.status,
            }

    if data.amount_kobo > wallet.balance_kobo:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Amount exceeds available wallet balance",
        )

    balance_before = wallet.balance_kobo
    txn = Transaction(
        user_id=current_user.id,
        transaction_type="wallet_to_salary",
        amount_kobo=data.amount_kobo,
        status="successful",
        reference=f"TXN-{wallet_id}-{data.idempotency_key or 'manual'}",
        idempotency_key=data.idempotency_key,
        description=f"Move to salary account from wallet {wallet.name}",
        source_account=f"Wallet: {wallet.name}",
        destination_account=f"Salary account {current_user.salary_account_number or ''}".strip(),
        wallet_id=wallet.id,
        balance_before_kobo=balance_before,
        balance_after_kobo=balance_before - data.amount_kobo,
    )
    db.add(txn)
    db.flush()
    ledger_service.post_legs(
        db, user_id=current_user.id, transaction_id=txn.id,
        debit=(ledger_service.WALLET, wallet.id),
        credit=(ledger_service.SALARY, current_user.id),
        amount_kobo=data.amount_kobo,
    )
    wallet.balance_kobo -= data.amount_kobo
    current_user.salary_balance_kobo += data.amount_kobo
    log_action(db, action="wallet.transfer_to_salary", user_id=current_user.id,
               resource_type="wallet", resource_id=wallet.id,
               details={"amount_kobo": data.amount_kobo})
    db.commit()
    db.refresh(txn)
    return {
        "message": "Funds moved to salary account",
        "transaction_id": txn.id,
        "reference": txn.reference,
        "status": txn.status,
        "wallet_balance_kobo": wallet.balance_kobo,
        "salary_balance_kobo": current_user.salary_balance_kobo,
    }
