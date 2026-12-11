from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    String,
    DateTime,
    ForeignKey,
    BigInteger,
    Numeric,
    Boolean
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class SplitRule(Base):
    __tablename__ = "split_rules"

    id: Mapped[int] = mapped_column(
        primary_key=True, index=True
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"),
        nullable=False
    )

    name: Mapped[str] = mapped_column(
        String(100), nullable=False
    )

    rule_type: Mapped[str] = mapped_column(
        String(20), nullable=False
    )

    amount_kobo: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )

    percentage: Mapped[Decimal | None] = mapped_column(
        Numeric, nullable=True
    )

    beneficiary_id: Mapped[int | None] = mapped_column(
        ForeignKey("beneficiaries.id"),
        nullable=True
    )

    wallet_id: Mapped[int | None] = mapped_column(
        ForeignKey("wallets.id"),
        nullable=True
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=True
    )