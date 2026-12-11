"""Application settings.

All configuration is environment-driven. Secrets must never be committed.
In production (ENVIRONMENT=production) a strong SECRET_KEY is mandatory.
"""

from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SECRET_KEY = "dev-only-insecure-secret-change-me"


class Settings(BaseSettings):
    app_name: str = "PaySplit"
    environment: str = "development"
    debug: bool = False

    # Database: PostgreSQL (Neon) in production, SQLite for local dev/tests.
    database_url: str = "sqlite:///./paysplit.db"

    # Security
    secret_key: str = DEV_SECRET_KEY
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 30
    cors_origins: str = "*"
    max_request_body_bytes: int = 1_048_576  # 1 MiB

    # Rate limiting (per IP, fixed window). Auth endpoints are stricter.
    auth_rate_limit_per_minute: int = 10
    api_rate_limit_per_minute: int = 300

    # Paystack (payment sandbox). Leave empty to use the clearly-labelled
    # sandbox provider that simulates provider responses without moving money.
    paystack_secret_key: str = ""
    paystack_base_url: str = "https://api.paystack.co"
    paystack_webhook_secret: str = ""  # defaults to paystack_secret_key

    # Dojah (Nigerian KYC sandbox). Leave empty for the sandbox KYC provider.
    dojah_api_key: str = ""
    dojah_app_id: str = ""
    dojah_base_url: str = "https://api.dojah.io/api/v1"

    # Email (SMTP). Leave smtp_host empty to log emails instead of sending.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "no-reply@paysplit.app"
    smtp_tls: bool = True

    # Admin seed account (created on startup when both are set).
    admin_email: str = ""
    admin_password: str = ""

    # Monthly external-disbursement limits per KYC tier (kobo).
    tier1_monthly_limit_kobo: int = 100_000_000  # NGN 1,000,000
    tier2_monthly_limit_kobo: int = 1_000_000_000  # NGN 10,000,000

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @field_validator("database_url", mode="before")
    @classmethod
    def _normalize_db_url(cls, v: str) -> str:
        if isinstance(v, str) and v.startswith("postgres://"):
            return v.replace("postgres://", "postgresql://", 1)
        return v

    @field_validator("secret_key", mode="after")
    @classmethod
    def _check_secret(cls, v: str, info) -> str:
        if info.data.get("environment") == "production":
            if v == DEV_SECRET_KEY or len(v) < 32:
                raise ValueError(
                    "SECRET_KEY must be set to a random value of at least 32 "
                    "characters when ENVIRONMENT=production"
                )
        return v

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def paystack_enabled(self) -> bool:
        return bool(self.paystack_secret_key)

    @property
    def paystack_webhook_secret_value(self) -> str:
        return self.paystack_webhook_secret or self.paystack_secret_key

    @property
    def dojah_enabled(self) -> bool:
        return bool(self.dojah_api_key and self.dojah_app_id)

    @property
    def smtp_enabled(self) -> bool:
        return bool(self.smtp_host)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
