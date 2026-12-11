from typing import Literal

from pydantic import BaseModel, Field, field_validator


class KYCVerifyRequest(BaseModel):
    identifier_type: Literal["nin", "bvn"]
    identifier: str = Field(min_length=11, max_length=11)
    liveness_check_id: str | None = Field(default=None, max_length=255)

    @field_validator("identifier")
    @classmethod
    def _digits_only(cls, v: str) -> str:
        if not v.isdigit():
            raise ValueError("NIN/BVN must contain digits only")
        return v


class KYCStatusResponse(BaseModel):
    kyc_status: str
    kyc_tier: int
    nin_last4: str | None
    bvn_last4: str | None
    liveness_status: str | None
    salary_account_status: str
    next_step: str
