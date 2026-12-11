from datetime import datetime, timezone

from app.database import UTCDateTime
from sqlalchemy import BigInteger, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class LedgerEntry(Base):
    """Double-entry ledger. Every movement posts a debit and a credit leg.

    account_type: salary_account | wallet | beneficiary | external_provider
    account_id:   user id for salary_account, wallet id, beneficiary id,
                  or 0 for the external provider suspense account.
    """

    __tablename__ = "ledger_entries"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    transaction_id: Mapped[int] = mapped_column(
        ForeignKey("transactions.id", ondelete="CASCADE"), index=True, nullable=False
    )
    account_type: Mapped[str] = mapped_column(String(30), nullable=False)
    account_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    debit_kobo: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    credit_kobo: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="NGN", nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=_now, index=True, nullable=False
    )
