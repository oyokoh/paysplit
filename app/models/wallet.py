
from datetime import datetime, timezone

from sqlalchemy import ForeignKey, String, DateTime, BigInteger
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Wallet(Base):
    __tablename__ = "wallets"

    id: Mapped[int] = mapped_column(
        primary_key=True, index=True
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"),
        nullable=False,
        unique=True
    )

    name: Mapped[str] = mapped_column(
        String(100), nullable=False
    )

    balance: Mapped[int] = mapped_column(
        BigInteger, default=0, nullable=False
    )

    currency: Mapped[str] = mapped_column(
        String(3), default="NGN", nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=True
    )
