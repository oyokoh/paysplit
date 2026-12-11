from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.beneficiary import Beneficiary
from app.models.user import User
from app.schemas.beneficiary import (
    BeneficiaryCreate,
    BeneficiaryResponse,
    BeneficiaryUpdate,
)
from app.security.crypto import (
    decrypt_value,
    encrypt_value,
    hmac_hash,
    mask_account_number,
)
from app.security.dependencies import require_email_verified
from app.services.audit_service import log_action
from app.services.paystack_service import get_payment_provider

router = APIRouter(prefix="/beneficiaries", tags=["Beneficiaries"])


def _to_response(beneficiary: Beneficiary) -> BeneficiaryResponse:
    account_number = decrypt_value(beneficiary.account_number_encrypted)
    return BeneficiaryResponse(
        id=beneficiary.id,
        name=beneficiary.name,
        category=beneficiary.category,
        bank_name=beneficiary.bank_name,
        bank_code=beneficiary.bank_code,
        account_number_masked=mask_account_number(account_number),
        account_name=beneficiary.account_name,
        narration=beneficiary.narration,
        is_active=beneficiary.is_active,
        created_at=beneficiary.created_at,
    )


def _get_owned(db: Session, user_id: int, beneficiary_id: int) -> Beneficiary:
    beneficiary = db.scalar(
        select(Beneficiary).where(
            Beneficiary.id == beneficiary_id, Beneficiary.user_id == user_id
        )
    )
    if beneficiary is None:
        raise HTTPException(status_code=404, detail="Beneficiary not found")
    return beneficiary


def _check_duplicate(
    db: Session, user_id: int, account_hash: str, bank_code: str,
    exclude_id: int | None = None,
) -> None:
    query = select(Beneficiary).where(
        Beneficiary.user_id == user_id,
        Beneficiary.account_number_hash == account_hash,
        Beneficiary.bank_code == bank_code,
    )
    if exclude_id is not None:
        query = query.where(Beneficiary.id != exclude_id)
    if db.scalar(query) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A beneficiary with this account number and bank already exists",
        )


@router.post("/", response_model=BeneficiaryResponse, status_code=status.HTTP_201_CREATED)
def create_beneficiary(
    data: BeneficiaryCreate,
    current_user: User = Depends(require_email_verified),
    db: Session = Depends(get_db),
):
    account_hash = hmac_hash(data.account_number)
    _check_duplicate(db, current_user.id, account_hash, data.bank_code)

    # Account-name lookup where the provider supports it (FR-12).
    account_name = get_payment_provider().resolve_account_name(
        account_number=data.account_number, bank_code=data.bank_code
    )

    beneficiary = Beneficiary(
        user_id=current_user.id,
        name=data.name,
        category=data.category,
        bank_name=data.bank_name,
        bank_code=data.bank_code,
        account_number_encrypted=encrypt_value(data.account_number),
        account_number_hash=account_hash,
        account_name=account_name,
        narration=data.narration,
    )
    db.add(beneficiary)
    db.flush()
    log_action(db, action="beneficiary.created", user_id=current_user.id,
               resource_type="beneficiary", resource_id=beneficiary.id)
    db.commit()
    db.refresh(beneficiary)
    return _to_response(beneficiary)


@router.get("/", response_model=list[BeneficiaryResponse])
def list_beneficiaries(
    current_user: User = Depends(require_email_verified),
    db: Session = Depends(get_db),
):
    beneficiaries = db.scalars(
        select(Beneficiary)
        .where(Beneficiary.user_id == current_user.id)
        .order_by(Beneficiary.id)
    ).all()
    return [_to_response(b) for b in beneficiaries]


@router.get("/{beneficiary_id}", response_model=BeneficiaryResponse)
def get_beneficiary(
    beneficiary_id: int,
    current_user: User = Depends(require_email_verified),
    db: Session = Depends(get_db),
):
    return _to_response(_get_owned(db, current_user.id, beneficiary_id))


@router.patch("/{beneficiary_id}", response_model=BeneficiaryResponse)
def update_beneficiary(
    beneficiary_id: int,
    data: BeneficiaryUpdate,
    current_user: User = Depends(require_email_verified),
    db: Session = Depends(get_db),
):
    beneficiary = _get_owned(db, current_user.id, beneficiary_id)
    updates = data.model_dump(exclude_unset=True)

    # Critical bank/account changes are revalidated (FR-12).
    if "account_number" in updates or "bank_code" in updates:
        new_account = updates.get("account_number") or decrypt_value(
            beneficiary.account_number_encrypted
        )
        new_bank_code = updates.get("bank_code") or beneficiary.bank_code
        _check_duplicate(
            db, current_user.id, hmac_hash(new_account), new_bank_code,
            exclude_id=beneficiary.id,
        )
        beneficiary.account_name = get_payment_provider().resolve_account_name(
            account_number=new_account, bank_code=new_bank_code
        )

    for field, value in updates.items():
        if field == "account_number":
            beneficiary.account_number_encrypted = encrypt_value(value)
            beneficiary.account_number_hash = hmac_hash(value)
        else:
            setattr(beneficiary, field, value)

    log_action(db, action="beneficiary.updated", user_id=current_user.id,
               resource_type="beneficiary", resource_id=beneficiary.id)
    db.commit()
    db.refresh(beneficiary)
    return _to_response(beneficiary)


@router.delete("/{beneficiary_id}")
def delete_beneficiary(
    beneficiary_id: int,
    current_user: User = Depends(require_email_verified),
    db: Session = Depends(get_db),
):
    beneficiary = _get_owned(db, current_user.id, beneficiary_id)
    # Historical transactions are preserved; only the destination is removed.
    log_action(db, action="beneficiary.deleted", user_id=current_user.id,
               resource_type="beneficiary", resource_id=beneficiary.id)
    db.delete(beneficiary)
    db.commit()
    return {"message": "Beneficiary deleted successfully"}
