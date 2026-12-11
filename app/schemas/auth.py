from datetime import datetime

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

from app.security.auth import validate_password_policy


def _normalize_email(v: str) -> str:
    return v.strip().lower()


class UserRegister(BaseModel):
    first_name: str = Field(min_length=2, max_length=100)
    last_name: str = Field(min_length=2, max_length=100)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    confirm_password: str = Field(min_length=8, max_length=128)

    _email = field_validator("email", mode="before")(_normalize_email)

    @model_validator(mode="after")
    def _check_passwords(self):
        if self.password != self.confirm_password:
            raise ValueError("Passwords do not match")
        error = validate_password_policy(self.password)
        if error:
            raise ValueError(error)
        return self


class UserLogin(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)

    _email = field_validator("email", mode="before")(_normalize_email)


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in_minutes: int


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=10)


class VerifyEmailRequest(BaseModel):
    token: str = Field(min_length=10)


class PasswordResetRequest(BaseModel):
    email: EmailStr

    _email = field_validator("email", mode="before")(_normalize_email)


class PasswordResetConfirm(BaseModel):
    token: str = Field(min_length=10)
    new_password: str = Field(min_length=8, max_length=128)
    confirm_password: str = Field(min_length=8, max_length=128)

    @model_validator(mode="after")
    def _check_passwords(self):
        if self.new_password != self.confirm_password:
            raise ValueError("Passwords do not match")
        error = validate_password_policy(self.new_password)
        if error:
            raise ValueError(error)
        return self


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)
    confirm_password: str = Field(min_length=8, max_length=128)

    @model_validator(mode="after")
    def _check_passwords(self):
        if self.new_password != self.confirm_password:
            raise ValueError("Passwords do not match")
        error = validate_password_policy(self.new_password)
        if error:
            raise ValueError(error)
        return self


class ProfileUpdate(BaseModel):
    country_code: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")
    phone_number: str | None = Field(default=None, min_length=7, max_length=20)
    expected_salary_day: int | None = Field(default=None, ge=1, le=31)
    notify_email: bool | None = None
    notify_push: bool | None = None


class UserResponse(BaseModel):
    id: int
    first_name: str
    last_name: str
    email: str
    phone_number: str | None
    country_code: str | None
    email_verified: bool
    kyc_status: str
    kyc_tier: int
    nin_last4: str | None
    bvn_last4: str | None
    liveness_status: str | None
    salary_account_number: str | None
    salary_bank_name: str | None
    salary_bank_code: str | None
    salary_account_status: str
    salary_balance_kobo: int
    expected_salary_day: int | None
    notify_email: bool
    notify_push: bool
    is_admin: bool
    created_at: datetime

    model_config = {"from_attributes": True}
