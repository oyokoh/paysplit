import os

os.environ.setdefault("DATABASE_URL", "sqlite:///./paysplit_test.db")
os.environ.setdefault("SECRET_KEY", "test-secret-key-at-least-32-chars-long")
os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("AUTH_RATE_LIMIT_PER_MINUTE", "10000")
os.environ.setdefault("API_RATE_LIMIT_PER_MINUTE", "10000")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.database import Base, engine
from app.main import app


def _reset_schema():
    """Reset the database to empty.

    The DATABASE_URL used for tests must point at a DISPOSABLE database.
    On PostgreSQL we drop and recreate the whole schema: this heals any
    legacy state (e.g. tables created by older model versions whose
    constraints carry different names) that metadata.drop_all could
    otherwise choke on. SQLite just gets drop_all/create_all.
    """
    if engine.dialect.name == "postgresql":
        with engine.begin() as conn:
            conn.execute(text("DROP SCHEMA public CASCADE"))
            conn.execute(text("CREATE SCHEMA public"))
    else:
        Base.metadata.drop_all(bind=engine)


@pytest.fixture(autouse=True)
def fresh_db():
    _reset_schema()
    Base.metadata.create_all(bind=engine)
    yield
    _reset_schema()


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c