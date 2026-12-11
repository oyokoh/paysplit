"""PaySplit API — automatic salary splitting backend.

Architecture: FastAPI + SQLAlchemy + PostgreSQL (Neon) / SQLite (dev).
Money is handled in integer kobo with a double-entry ledger; splits are
idempotent and never double-run for the same pay cycle.
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select

from app.config import settings
from app.database import Base, SessionLocal, engine
from app.middleware import (
    BodySizeMiddleware,
    RateLimitMiddleware,
    SecurityHeadersMiddleware,
)
import app.models  # noqa: F401  (ensure all tables are registered)
from app.models import User
from app.routes import (
    admin,
    auth,
    beneficiaries,
    dashboard,
    kyc,
    notifications,
    split_rules,
    splits,
    transactions,
    wallets,
    webhooks,
)
from app.security.auth import hash_password

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("paysplit")


def _seed_admin() -> None:
    if not (settings.admin_email and settings.admin_password):
        return
    with SessionLocal() as db:
        existing = db.scalar(
            select(User).where(User.email == settings.admin_email.strip().lower())
        )
        if existing is None:
            db.add(
                User(
                    first_name="Platform",
                    last_name="Admin",
                    email=settings.admin_email.strip().lower(),
                    hashed_password=hash_password(settings.admin_password),
                    email_verified=True,
                    kyc_status="approved",
                    kyc_tier=2,
                    is_admin=True,
                )
            )
            db.commit()
            logger.info("admin account seeded email=%s", settings.admin_email)


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    _seed_admin()
    logger.info(
        "PaySplit API started environment=%s paystack=%s dojah=%s smtp=%s",
        settings.environment,
        "live" if settings.paystack_enabled else "sandbox",
        "live" if settings.dojah_enabled else "sandbox",
        "live" if settings.smtp_enabled else "sandbox",
    )
    yield


app = FastAPI(
    title="PaySplit API",
    description=(
        "Automatic salary splitting API. Users receive salary into a dedicated "
        "collection account; PaySplit distributes it to wallets and beneficiaries "
        "according to priority-ordered split rules. All amounts are in kobo (NGN). "
        "Auth: register -> verify email -> complete profile -> KYC -> configure "
        "wallets/beneficiaries/rules -> salary pay-in triggers automatic split."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(BodySizeMiddleware)
app.add_middleware(RateLimitMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Paystack-Signature"],
)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    # exc.errors() can carry non-serializable exception objects in `ctx`.
    errors = []
    for error in exc.errors():
        clean = {
            "loc": [str(loc) for loc in error.get("loc", [])],
            "msg": error.get("msg", "Invalid value"),
            "type": error.get("type", "value_error"),
        }
        errors.append(clean)
    return JSONResponse(
        status_code=422,
        content={"detail": "Validation error", "errors": errors},
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    logger.exception("unhandled error path=%s", request.url.path)
    return JSONResponse(
        status_code=500, content={"detail": "Internal server error"}
    )


@app.get("/health", tags=["Health"])
def health():
    return {"status": "ok", "service": "paysplit-api"}


@app.get("/ready", tags=["Health"])
def ready():
    from sqlalchemy import text

    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return {"status": "ready", "database": "ok"}


app.include_router(auth.router)
app.include_router(kyc.router)
app.include_router(wallets.router)
app.include_router(beneficiaries.router)
app.include_router(split_rules.router)
app.include_router(splits.router)
app.include_router(transactions.router)
app.include_router(dashboard.router)
app.include_router(notifications.router)
app.include_router(webhooks.router)
app.include_router(admin.router)


@app.get("/", tags=["Health"])
def home():
    return {
        "message": "Welcome to PaySplit API",
        "docs": "/docs",
        "health": "/health",
    }
