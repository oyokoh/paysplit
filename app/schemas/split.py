from datetime import datetime

from pydantic import BaseModel, Field


class SplitCalculationRequest(BaseModel):
    salary_kobo: int = Field(gt=0)


class SplitExecuteRequest(BaseModel):
    """Manual Run Now. The split base defaults to the full unallocated
    salary balance. An explicit amount_kobo may be provided (<= balance)."""

    amount_kobo: int | None = Field(default=None, gt=0)
    idempotency_key: str | None = Field(default=None, max_length=255)


class AllocationResponse(BaseModel):
    id: int
    split_rule_id: int | None
    rule_name: str
    destination_type: str
    destination_name: str
    priority: int
    requested_kobo: int
    allocated_kobo: int
    available_kobo: int | None
    status: str
    reason: str | None
    transaction_id: int | None

    model_config = {"from_attributes": True}


class ExecutionResponse(BaseModel):
    id: int
    reference: str
    trigger_type: str
    status: str
    salary_amount_kobo: int
    total_allocated_kobo: int
    total_wallet_kobo: int
    total_beneficiary_kobo: int
    remaining_kobo: int
    source_transaction_id: int | None
    failure_reason: str | None
    allocations: list[AllocationResponse] = []
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
