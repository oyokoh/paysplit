from pydantic import BaseModel, Field


class BeneficiaryCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    account_number: str = Field(min_length=10, max_length=20)
    bank_name: str = Field(min_length=2, max_length=100)
    bank_code: str = Field(min_length=1, max_length=20)


class BeneficiaryResponse(BaseModel):
    id: int
    name: str
    account_number: str
    bank_name: str
    bank_code: str

    class Config:
        from_attributes = True