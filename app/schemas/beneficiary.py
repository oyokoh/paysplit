from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

BeneficiaryCategory = Literal[
    "Family", "Personal", "Rent", "Utilities", "Education", "Bills", "Other",
]


class BeneficiaryCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    category: BeneficiaryCategory = "Family"
    bank_name: str = Field(min_length=2, max_length=100)
    bank_code: str = Field(min_length=1, max_length=20)
    account_number: str = Field(min_length=10, max_length=20)
    narration: str | None = Field(default=None, max_length=100)

    @field_validator("account_number", mode="before")
    @classmethod
    def _digits_only(cls, v: str) -> str:
        if isinstance(v, str):
            v = v.replace(" ", "").replace("-", "")
        return v

    @field_validator("account_number")
    @classmethod
    def _validate_account_number(cls, v: str) -> str:
        if not v.isdigit():
            raise ValueError("Account number must contain digits only")
        return v


class BeneficiaryUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    category: BeneficiaryCategory | None = None
    bank_name: str | None = Field(default=None, min_length=2, max_length=100)
    bank_code: str | None = Field(default=None, min_length=1, max_length=20)
    account_number: str | None = Field(default=None, min_length=10, max_length=20)
    narration: str | None = Field(default=None, max_length=100)

    @field_validator("account_number", mode="before")
    @classmethod
    def _digits_only(cls, v):
        if isinstance(v, str):
            v = v.replace(" ", "").replace("-", "")
        return v

    @field_validator("account_number")
    @classmethod
    def _validate_account_number(cls, v):
        if v is not None and not v.isdigit():
            raise ValueError("Account number must contain digits only")
        return v


class BeneficiaryResponse(BaseModel):
    id: int
    name: str
    category: str
    bank_name: str
    bank_code: str
    account_number_masked: str
    account_name: str | None
    narration: str | None
    is_active: bool
    created_at: datetime

    model_config = {"from_attributes": True}
