from datetime import datetime, timezone

from app.database import UTCDateTime
from sqlalchemy import BigInteger, Boolean, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    first_name: Mapped[str] = mapped_column(String(100), nullable=False)
    last_name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str] = mapped_column(
        String(255), unique=True, index=True, nullable=False
    )
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)

    # Profile
    country_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    phone_number: Mapped[str | None] = mapped_column(String(20), nullable=True)

    # Email verification (separate from KYC)
    email_verified: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )

    # KYC: not_started | in_progress | pending | action_required | approved | rejected
    kyc_status: Mapped[str] = mapped_column(
        String(20), default="not_started", nullable=False
    )
    kyc_tier: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    kyc_provider_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    nin_last4: Mapped[str | None] = mapped_column(String(4), nullable=True)
    bvn_last4: Mapped[str | None] = mapped_column(String(4), nullable=True)
    liveness_status: Mapped[str | None] = mapped_column(String(20), nullable=True)

    # Dedicated salary collection account (provisioned after KYC approval)
    salary_account_number: Mapped[str | None] = mapped_column(
        String(20), unique=True, nullable=True
    )
    salary_bank_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    salary_bank_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    salary_account_status: Mapped[str] = mapped_column(
        String(20), default="not_provisioned", nullable=False
    )
    salary_account_provider: Mapped[str | None] = mapped_column(
        String(30), nullable=True
    )
    salary_balance_kobo: Mapped[int] = mapped_column(
        BigInteger, default=0, nullable=False
    )
    expected_salary_day: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Notification preferences
    notify_email: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notify_push: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # Admin / account state
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Bumped on password reset/change: invalidates all outstanding JWTs.
    token_version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_login_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    locked_until: Mapped[datetime | None] = mapped_column(
        UTCDateTime(), nullable=True
    )
    last_login_at: Mapped[datetime | None] = mapped_column(
        UTCDateTime(), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=_now, onupdate=_now, nullable=False
    )

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()
