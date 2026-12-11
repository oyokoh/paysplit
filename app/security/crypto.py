"""At-rest protection for sensitive values.

Beneficiary account numbers are encrypted with Fernet (key derived from
SECRET_KEY) and indexed by an HMAC hash so duplicates can be detected
without storing plaintext.
"""

import base64
import hashlib
import hmac

from cryptography.fernet import Fernet

from app.config import settings


def _fernet() -> Fernet:
    digest = hashlib.sha256(settings.secret_key.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_value(plaintext: str) -> str:
    return _fernet().encrypt(plaintext.encode()).decode()


def decrypt_value(ciphertext: str) -> str:
    return _fernet().decrypt(ciphertext.encode()).decode()


def hmac_hash(value: str) -> str:
    return hmac.new(
        settings.secret_key.encode(), value.encode(), hashlib.sha256
    ).hexdigest()


def sha256_hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def mask_account_number(account_number: str) -> str:
    if len(account_number) <= 4:
        return "****"
    return f"****{account_number[-4:]}"
