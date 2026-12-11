
from pydantic import BaseModel, Field


class WalletCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)


class WalletResponse(BaseModel):
    id: int
    name: str
    balance: int
    currency: str

    class Config:
        from_attributes = True
