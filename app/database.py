"""Database engine/session management.

PostgreSQL in production (Neon), SQLite for local development and tests.
"""

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import settings


class Base(DeclarativeBase):
    pass


def _connect_args(url: str) -> dict:
    if url.startswith("sqlite"):
        return {"check_same_thread": False}
    return {}


engine = create_engine(
    settings.database_url,
    connect_args=_connect_args(settings.database_url),
    pool_pre_ping=True,
)

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Consistent datetime handling across SQLite (naive) and PostgreSQL.
# Stored as naive UTC; every value read back is timezone-aware UTC, so all
# comparisons in the codebase can safely use timezone-aware datetimes.
# ---------------------------------------------------------------------------
from datetime import datetime as _dt, timezone as _tz

from sqlalchemy.types import DateTime as _DateTime, TypeDecorator as _TypeDecorator


class UTCDateTime(_TypeDecorator):
    impl = _DateTime
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=_tz.utc)
        return value.astimezone(_tz.utc).replace(tzinfo=None)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=_tz.utc)
        return value.astimezone(_tz.utc)
