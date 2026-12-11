from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class _RuleFields(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    rule_type: Literal["fixed", "percentage"]
    amount_kobo: int | None = Field(default=None, gt=0)
    percentage: Decimal | None = Field(default=None, gt=0, le=100)
    beneficiary_id: int | None = None
    wallet_id: int | None = None
    priority: int = Field(default=10, ge=1, le=10)

    @model_validator(mode="after")
    def _validate_rule(self):
        if self.rule_type == "fixed":
            if self.amount_kobo is None or self.percentage is not None:
                raise ValueError("Fixed rules require amount_kobo only")
        else:
            if self.percentage is None or self.amount_kobo is not None:
                raise ValueError("Percentage rules require percentage only")
        if (self.beneficiary_id is None) == (self.wallet_id is None):
            raise ValueError("Choose exactly one beneficiary or wallet")
        return self


class SplitRuleCreate(_RuleFields):
    status: Literal["draft", "active"] = "draft"


class SplitRuleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    rule_type: Literal["fixed", "percentage"] | None = None
    amount_kobo: int | None = Field(default=None, gt=0)
    percentage: Decimal | None = Field(default=None, gt=0, le=100)
    priority: int | None = Field(default=None, ge=1, le=10)
    status: Literal["draft", "active", "paused"] | None = None

    @model_validator(mode="after")
    def _validate_partial(self):
        # When rule_type is provided, the matching value must be present.
        if self.rule_type == "fixed" and self.amount_kobo is None:
            raise ValueError("Fixed rules require amount_kobo")
        if self.rule_type == "percentage" and self.percentage is None:
            raise ValueError("Percentage rules require percentage")
        return self


class SplitRuleResponse(BaseModel):
    id: int
    name: str
    rule_type: str
    amount_kobo: int | None
    percentage: Decimal | None
    beneficiary_id: int | None
    wallet_id: int | None
    priority: int
    status: str
    is_active: bool
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
