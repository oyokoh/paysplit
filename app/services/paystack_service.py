"""Paystack integration (test mode) with a sandbox fallback.

When PAYSTACK_SECRET_KEY is set, real Paystack sandbox API calls are made
for dedicated account provisioning, account-name resolution and transfers.
When it is not set, a sandbox provider simulates the same interface so the
full flow remains exercisable locally. Sandbox results are always labelled
with provider="sandbox" and never represent real money movement.
"""

import hashlib
import hmac
import logging
import uuid
from dataclasses import dataclass

import httpx

from app.config import settings

logger = logging.getLogger("paysplit.paystack")


@dataclass
class TransferResult:
    status: str  # successful | failed | pending (uncertain)
    provider_reference: str | None
    message: str


@dataclass
class DedicatedAccountResult:
    account_number: str
    bank_name: str
    bank_code: str
    provider: str
    provider_reference: str | None


class SandboxPaymentProvider:
    """Simulates Paystack responses. No money moves."""

    name = "sandbox"

    def create_dedicated_account(self, *, email: str, name: str) -> DedicatedAccountResult:
        digest = hashlib.sha256(f"{email}:{name}".encode()).hexdigest()
        account_number = str(10_000_000_000 + int(digest[:8], 16) % 90_000_000_000)
        return DedicatedAccountResult(
            account_number=account_number,
            bank_name="PaySplit MFB (Sandbox)",
            bank_code="999",
            provider="sandbox",
            provider_reference=f"sandbox-dedicated-{digest[:12]}",
        )

    def resolve_account_name(self, *, account_number: str, bank_code: str) -> str | None:
        return None  # sandbox cannot resolve names

    def initiate_transfer(
        self, *, amount_kobo: int, account_number: str, bank_code: str,
        name: str, reference: str, narration: str | None = None,
    ) -> TransferResult:
        return TransferResult(
            status="successful",
            provider_reference=f"sandbox-transfer-{uuid.uuid4().hex[:12]}",
            message="Sandbox transfer simulated successfully",
        )

    def verify_transfer(self, provider_reference: str) -> TransferResult:
        return TransferResult(
            status="successful",
            provider_reference=provider_reference,
            message="Sandbox transfer verified",
        )


class PaystackPaymentProvider:
    """Real Paystack REST API (test mode keys)."""

    name = "paystack"

    def __init__(self):
        self._client = httpx.Client(
            base_url=settings.paystack_base_url,
            headers={
                "Authorization": f"Bearer {settings.paystack_secret_key}",
                "Content-Type": "application/json",
            },
            timeout=15.0,
        )

    def create_dedicated_account(self, *, email: str, name: str) -> DedicatedAccountResult:
        resp = self._client.post(
            "/dedicated_account",
            json={"email": email, "preferred_bank": "test-bank"},
        )
        resp.raise_for_status()
        data = resp.json()["data"]
        return DedicatedAccountResult(
            account_number=str(data["account_number"]),
            bank_name=str(data.get("bank_name") or "Paystack"),
            bank_code=str(data.get("bank_code") or ""),
            provider="paystack",
            provider_reference=str(data.get("customer_code") or ""),
        )

    def resolve_account_name(self, *, account_number: str, bank_code: str) -> str | None:
        try:
            resp = self._client.get(
                "/bank/resolve",
                params={"account_number": account_number, "bank_code": bank_code},
            )
            resp.raise_for_status()
            return resp.json()["data"].get("account_name")
        except Exception:
            logger.exception("account name resolution failed")
            return None

    def initiate_transfer(
        self, *, amount_kobo: int, account_number: str, bank_code: str,
        name: str, reference: str, narration: str | None = None,
    ) -> TransferResult:
        try:
            resp = self._client.post(
                "/transfer",
                json={
                    "source": "balance",
                    "amount": amount_kobo,
                    "destination": account_number,
                    "currency": "NGN",
                    "reference": reference,
                    "narration": narration or "PaySplit salary split",
                },
            )
            if resp.status_code in (200, 201):
                data = resp.json().get("data", {})
                return TransferResult(
                    "successful", str(data.get("reference") or reference),
                    "Transfer initiated successfully",
                )
            body = resp.text[:500]
            logger.warning("paystack transfer rejected status=%s body=%s", resp.status_code, body)
            return TransferResult("failed", reference, f"Provider rejected transfer: {body}")
        except httpx.TimeoutException:
            # Uncertain outcome: must be reconciled before any retry (FR-28).
            logger.warning("paystack transfer timed out reference=%s", reference)
            return TransferResult("pending", reference, "Provider response timed out; outcome uncertain")
        except Exception as exc:
            logger.exception("paystack transfer error reference=%s", reference)
            return TransferResult("pending", reference, f"Provider error: {exc}")

    def verify_transfer(self, provider_reference: str) -> TransferResult:
        try:
            resp = self._client.get(f"/transfer/{provider_reference}")
            resp.raise_for_status()
            data = resp.json().get("data", {})
            status = str(data.get("status", "")).lower()
            if status in ("success", "successful"):
                return TransferResult("successful", provider_reference, "Transfer confirmed")
            if status in ("failed", "reversed", "abandoned"):
                return TransferResult("failed", provider_reference, f"Transfer {status}")
            return TransferResult("pending", provider_reference, f"Transfer status: {status}")
        except Exception as exc:
            return TransferResult("pending", provider_reference, f"Could not verify: {exc}")


def get_payment_provider():
    if settings.paystack_enabled:
        return PaystackPaymentProvider()
    return SandboxPaymentProvider()


def verify_webhook_signature(raw_body: bytes, signature: str | None) -> bool:
    """Paystack signs webhook payloads with HMAC-SHA512 of the raw body."""
    secret = settings.paystack_webhook_secret_value
    if not secret or not signature:
        return False
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha512).hexdigest()
    return hmac.compare_digest(expected, signature)
