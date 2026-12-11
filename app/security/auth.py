"""Password hashing (Argon2id) and JWT access tokens."""

import secrets
import uuid
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from jose import jwt

from app.config import settings
from app.security.crypto import sha256_hash

ALGORITHM = "HS256"
password_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(password: str, hashed_password: str) -> bool:
    try:
        return password_hasher.verify(hashed_password, password)
    except (VerifyMismatchError, InvalidHashError, Exception):
        return False


# Precomputed hash used to keep login timing constant for unknown emails.
_DUMMY_HASH = password_hasher.hash("paysplit-dummy-password-for-timing")


def dummy_verify(password: str) -> bool:
    verify_password(password, _DUMMY_HASH)
    return False


def validate_password_policy(password: str) -> str | None:
    """Returns an error message, or None when the password is acceptable."""
    if len(password) < 8:
        return "Password must be at least 8 characters long"
    if not any(c.isupper() for c in password):
        return "Password must contain at least one uppercase letter"
    if not any(c.islower() for c in password):
        return "Password must contain at least one lowercase letter"
    if not any(c.isdigit() for c in password):
        return "Password must contain at least one digit"
    return None


def create_access_token(user_id: int, token_version: int = 0) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "type": "access",
        "ver": token_version,
        "jti": uuid.uuid4().hex,
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_expire_minutes),
    }
    return jwt.encode(payload, settings.secret_key, algorithm=ALGORITHM)


def decode_access_token(token: str) -> dict:
    payload = jwt.decode(token, settings.secret_key, algorithms=[ALGORITHM])
    if payload.get("type") != "access":
        raise ValueError("Invalid token type")
    return payload


def generate_refresh_token() -> tuple[str, str]:
    """Returns (raw_token, token_hash). Only the hash is stored."""
    raw = secrets.token_urlsafe(48)
    return raw, sha256_hash(raw)


def generate_one_time_token() -> tuple[str, str]:
    raw = secrets.token_urlsafe(32)
    return raw, sha256_hash(raw)
