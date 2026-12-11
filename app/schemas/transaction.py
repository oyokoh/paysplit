from datetime import datetime

from pydantic import BaseModel, ConfigDict


class TransactionResponse(BaseModel):
    id: int
    transaction_type: str
    amount_kobo: int
    status: str
    reference: str
    description: str | None
    created_at: datetime | None

    model_config = ConfigDict(from_attributes=True)