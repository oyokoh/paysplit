from pydantic import BaseModel, Field


class SplitCalculationRequest(BaseModel):
    salary_kobo: int = Field(gt=0)