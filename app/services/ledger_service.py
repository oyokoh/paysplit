"""Double-entry ledger (FR-27).

Every financial movement posts balanced debit/credit legs. Cached balance
columns (User.salary_balance_kobo, Wallet.balance_kobo) are updated in the
same database transaction as the ledger rows, and `reconcile` can prove
they agree with the ledger at any time.
"""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.ledger import LedgerEntry
from app.models.transaction import Transaction
from app.models.user import User
from app.models.wallet import Wallet

# account_type values
SALARY = "salary_account"
WALLET = "wallet"
BENEFICIARY = "beneficiary"
EXTERNAL = "external_provider"


def post_legs(
    db: Session,
    *,
    user_id: int,
    transaction_id: int,
    debit: tuple[str, int],
    credit: tuple[str, int],
    amount_kobo: int,
    currency: str = "NGN",
) -> None:
    """debit/credit are (account_type, account_id) pairs."""
    db.add(
        LedgerEntry(
            user_id=user_id,
            transaction_id=transaction_id,
            account_type=debit[0],
            account_id=debit[1],
            debit_kobo=amount_kobo,
            credit_kobo=0,
            currency=currency,
        )
    )
    db.add(
        LedgerEntry(
            user_id=user_id,
            transaction_id=transaction_id,
            account_type=credit[0],
            account_id=credit[1],
            debit_kobo=0,
            credit_kobo=amount_kobo,
            currency=currency,
        )
    )


def ledger_balance(db: Session, account_type: str, account_id: int) -> int:
    """Net credit balance (credits - debits) for an account."""
    total = db.scalar(
        select(
            func.coalesce(
                func.sum(LedgerEntry.credit_kobo - LedgerEntry.debit_kobo), 0
            )
        ).where(
            LedgerEntry.account_type == account_type,
            LedgerEntry.account_id == account_id,
        )
    )
    return int(total or 0)


def reconcile(db: Session, user: User) -> dict:
    """Compare cached balances against the ledger. Returns a report."""
    salary_ledger = ledger_balance(db, SALARY, user.id)
    wallets = db.scalars(
        select(Wallet).where(Wallet.user_id == user.id)
    ).all()
    wallet_report = []
    all_ok = salary_ledger == user.salary_balance_kobo
    for wallet in wallets:
        wallet_ledger = ledger_balance(db, WALLET, wallet.id)
        ok = wallet_ledger == wallet.balance_kobo
        all_ok = all_ok and ok
        wallet_report.append(
            {
                "wallet_id": wallet.id,
                "cached_kobo": wallet.balance_kobo,
                "ledger_kobo": wallet_ledger,
                "ok": ok,
            }
        )
    # Every transaction must have exactly two balanced legs.
    unbalanced = db.scalars(
        select(Transaction.id)
        .outerjoin(LedgerEntry, LedgerEntry.transaction_id == Transaction.id)
        .where(Transaction.user_id == user.id)
        .group_by(Transaction.id)
        .having(func.count(LedgerEntry.id) != 2)
    ).all()
    all_ok = all_ok and not unbalanced
    return {
        "salary_cached_kobo": user.salary_balance_kobo,
        "salary_ledger_kobo": salary_ledger,
        "wallets": wallet_report,
        "unbalanced_transaction_ids": list(unbalanced),
        "ok": all_ok,
    }
