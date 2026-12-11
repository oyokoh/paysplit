from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

WalletCategory = Literal[
    "Savings", "Emergency", "Rent", "Bills", "Education", "Travel",
    "Investment", "Other",
]


class WalletCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    category: WalletCategory = "Savings"
    description: str | None = Field(default=None, max_length=255)
    target_amount_kobo: int | None = Field(default=None, gt=0)


class WalletUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    category: WalletCategory | None = None
    description: str | None = Field(default=None, max_length=255)
    target_amount_kobo: int | None = Field(default=None, gt=0)


class WalletResponse(BaseModel):
    id: int
    name: str
    category: str
    description: str | None
    balance_kobo: int
    target_amount_kobo: int | None
    target_progress_percent: float | None = None
    total_allocated_kobo: int = 0
    total_moved_to_salary_kobo: int = 0
    currency: str
    is_active: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class TransferToSalaryRequest(BaseModel):
    amount_kobo: int = Field(gt=0)
    idempotency_key: str | None = Field(default=None, max_length=255)
