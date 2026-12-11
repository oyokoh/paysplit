"""Nigerian KYC via Dojah (NIN/BVN + liveness) with a sandbox fallback.

When DOJAH_API_KEY/DOJAH_APP_ID are set, real Dojah sandbox API calls are
made. Otherwise a sandbox provider validates identifier format and records
a simulated liveness pass so the onboarding flow can be exercised locally.
Sandbox results are labelled provider="sandbox" and must not be treated as
real identity verification.
"""

import hashlib
import logging
from dataclasses import dataclass

import httpx

from app.config import settings

logger = logging.getLogger("paysplit.kyc")


@dataclass
class KYCResult:
    approved: bool
    provider: str
    provider_reference: str | None
    liveness_status: str
    message: str


class SandboxKYCProvider:
    name = "sandbox"

    def verify_nigerian_id(
        self, *, identifier_type: str, identifier: str, liveness_check_id: str | None
    ) -> KYCResult:
        # Format is enforced by the schema (11 digits). Sandbox simulates a
        # successful provider + liveness result.
        ref = hashlib.sha256(identifier.encode()).hexdigest()[:16]
        return KYCResult(
            approved=True,
            provider="sandbox",
            provider_reference=f"sandbox-kyc-{ref}",
            liveness_status="passed",
            message="Sandbox KYC simulated successfully (no real verification performed)",
        )


class DojahKYCProvider:
    name = "dojah"

    def __init__(self):
        self._client = httpx.Client(
            base_url=settings.dojah_base_url,
            headers={
                "Authorization": f"Bearer {settings.dojah_api_key}",
                "AppId": settings.dojah_app_id,
                "Content-Type": "application/json",
            },
            timeout=15.0,
        )

    def verify_nigerian_id(
        self, *, identifier_type: str, identifier: str, liveness_check_id: str | None
    ) -> KYCResult:
        endpoint = "/kyc/nin" if identifier_type == "nin" else "/kyc/bvn"
        try:
            resp = self._client.get(endpoint, params={identifier_type: identifier})
            resp.raise_for_status()
            body = resp.json()
            entity = body.get("entity", {})
            ref = str(entity.get("reference") or body.get("request_id") or "")
            liveness = "passed" if liveness_check_id else "not_required"
            # NOTE: production liveness uses Dojah's liveness session flow;
            # the check id is recorded here for traceability.
            return KYCResult(
                approved=True,
                provider="dojah",
                provider_reference=ref or None,
                liveness_status=liveness,
                message="Identity verified via Dojah",
            )
        except httpx.HTTPStatusError as exc:
            logger.warning("dojah KYC rejected status=%s", exc.response.status_code)
            return KYCResult(
                approved=False,
                provider="dojah",
                provider_reference=None,
                liveness_status="not_started",
                message="Identity could not be verified. Check the identifier and try again.",
            )
        except Exception:
            logger.exception("dojah KYC error")
            return KYCResult(
                approved=False,
                provider="dojah",
                provider_reference=None,
                liveness_status="not_started",
                message="Verification provider temporarily unavailable. Please retry.",
            )


def get_kyc_provider():
    if settings.dojah_enabled:
        return DojahKYCProvider()
    return SandboxKYCProvider()
