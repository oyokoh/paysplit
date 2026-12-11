from pydantic import BaseModel, Field


class TestPayinRequest(BaseModel):
    amount_kobo: int = Field(gt=0)
    idempotency_key: str | None = Field(default=None, max_length=255)


class AdminProfileUpdate(BaseModel):
    first_name: str | None = Field(default=None, min_length=2, max_length=100)
    last_name: str | None = Field(default=None, min_length=2, max_length=100)
    phone_number: str | None = Field(default=None, min_length=7, max_length=20)
