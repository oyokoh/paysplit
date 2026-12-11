from datetime import datetime

from pydantic import BaseModel


class TransactionResponse(BaseModel):
    id: int
    transaction_type: str
    amount_kobo: int
    fee_kobo: int
    status: str
    reference: str
    provider_reference: str | None
    description: str | None
    failure_reason: str | None
    source_account: str | None
    destination_account: str | None
    beneficiary_id: int | None
    wallet_id: int | None
    split_rule_id: int | None
    split_execution_id: int | None
    balance_before_kobo: int | None
    balance_after_kobo: int | None
    currency: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
