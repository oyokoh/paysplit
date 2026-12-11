from datetime import datetime, timezone

from app.database import UTCDateTime
from sqlalchemy import BigInteger, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Transaction(Base):
    """Authoritative record of every financial movement.

    type: salary_received | wallet_allocation | beneficiary_transfer |
          wallet_to_salary | reversal
    status: pending | successful | failed | reversed
    """

    __tablename__ = "transactions"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    transaction_type: Mapped[str] = mapped_column(
        String(30), index=True, nullable=False
    )
    amount_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False)
    fee_kobo: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(20), index=True, nullable=False)
    reference: Mapped[str] = mapped_column(
        String(255), unique=True, index=True, nullable=False
    )
    provider_reference: Mapped[str | None] = mapped_column(
        String(255), unique=True, nullable=True
    )
    idempotency_key: Mapped[str | None] = mapped_column(
        String(255), unique=True, nullable=True
    )
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_account: Mapped[str | None] = mapped_column(String(120), nullable=True)
    destination_account: Mapped[str | None] = mapped_column(String(120), nullable=True)
    beneficiary_id: Mapped[int | None] = mapped_column(
        ForeignKey("beneficiaries.id", ondelete="SET NULL"), nullable=True
    )
    wallet_id: Mapped[int | None] = mapped_column(
        ForeignKey("wallets.id", ondelete="SET NULL"), nullable=True
    )
    split_rule_id: Mapped[int | None] = mapped_column(
        ForeignKey("split_rules.id", ondelete="SET NULL"), nullable=True
    )
    split_execution_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "split_executions.id",
            ondelete="SET NULL",
            name="fk_transaction_split_execution",
            use_alter=True,  # breaks the transactions <-> split_executions cycle
        ),
        nullable=True,
    )
    balance_before_kobo: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    balance_after_kobo: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    currency: Mapped[str] = mapped_column(String(3), default="NGN", nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=_now, index=True, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=_now, onupdate=_now, nullable=False
    )