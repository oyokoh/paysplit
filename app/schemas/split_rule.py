from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class SplitRuleCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)

    rule_type: Literal["percentage", "fixed"]

    amount_kobo: int | None = Field(default=None, gt=0)

    percentage: Decimal | None = Field(
        default=None, gt=0, le=100
    )

    beneficiary_id: int | None = None

    wallet_id: int | None = None

    @model_validator(mode="after")
    def validate_rule(self):
        if self.rule_type == "fixed":
            if self.amount_kobo is None or self.percentage is not None:
                raise ValueError(
                    "Fixed rules require amount_kobo only"
                )

        if self.rule_type == "percentage":
            if self.percentage is None or self.amount_kobo is not None:
                raise ValueError(
                    "Percentage rules require percentage only"
                )

        if (self.beneficiary_id is None) == (self.wallet_id is None):
            raise ValueError(
                "Choose exactly one beneficiary or wallet"
            )

        return self


class SplitRuleResponse(BaseModel):
    id: int
    name: str
    rule_type: str
    amount_kobo: int | None
    percentage: Decimal | None
    beneficiary_id: int | None
    wallet_id: int | None
    is_active: bool

    class Config:
        from_attributes = True