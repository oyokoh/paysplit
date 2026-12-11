from datetime import datetime, timezone

from app.database import UTCDateTime
from sqlalchemy import BigInteger, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class SplitExecution(Base):
    """One run of the split engine against a salary payment (automatic) or
    against currently available unallocated funds (manual Run Now).

    trigger_type: automatic | manual | admin_test
    status: pending | successful | partially_completed | failed
    """

    __tablename__ = "split_executions"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    reference: Mapped[str] = mapped_column(
        String(255), unique=True, index=True, nullable=False
    )
    trigger_type: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(25), index=True, nullable=False)
    salary_amount_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False)
    total_allocated_kobo: Mapped[int] = mapped_column(
        BigInteger, default=0, nullable=False
    )
    total_wallet_kobo: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    total_beneficiary_kobo: Mapped[int] = mapped_column(
        BigInteger, default=0, nullable=False
    )
    remaining_kobo: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    source_transaction_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "transactions.id",
            ondelete="SET NULL",
            name="fk_split_execution_source_transaction",
            use_alter=True,  # breaks the transactions <-> split_executions cycle
        ),
        nullable=True,
    )
    idempotency_key: Mapped[str | None] = mapped_column(
        String(255), unique=True, nullable=True
    )
    initiated_by_admin_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=_now, index=True, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=_now, onupdate=_now, nullable=False
    )


class SplitAllocation(Base):
    """Per-rule outcome inside an execution, including skipped rules."""

    __tablename__ = "split_allocations"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    execution_id: Mapped[int] = mapped_column(
        ForeignKey("split_executions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    split_rule_id: Mapped[int | None] = mapped_column(
        ForeignKey("split_rules.id", ondelete="SET NULL"), nullable=True
    )
    rule_name: Mapped[str] = mapped_column(String(100), nullable=False)
    destination_type: Mapped[str] = mapped_column(String(20), nullable=False)
    destination_name: Mapped[str] = mapped_column(String(100), nullable=False)
    priority: Mapped[int] = mapped_column(default=10, nullable=False)
    requested_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False)
    allocated_kobo: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    available_kobo: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    # successful | pending | failed | skipped
    reason: Mapped[str | None] = mapped_column(String(100), nullable=True)
    transaction_id: Mapped[int | None] = mapped_column(
        ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=_now, nullable=False
    )