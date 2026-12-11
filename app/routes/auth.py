from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models.platform import AuthToken, RefreshToken
from app.models.user import User
from app.schemas.auth import (
    ChangePasswordRequest,
    PasswordResetConfirm,
    PasswordResetRequest,
    ProfileUpdate,
    RefreshRequest,
    TokenResponse,
    UserLogin,
    UserRegister,
    UserResponse,
    VerifyEmailRequest,
)
from app.security.auth import (
    create_access_token,
    dummy_verify,
    generate_one_time_token,
    generate_refresh_token,
    hash_password,
    verify_password,
)
from app.security.crypto import sha256_hash
from app.security.dependencies import get_current_user, require_email_verified
from app.services.audit_service import log_action
from app.services.notification_service import notify

router = APIRouter(prefix="/auth", tags=["Authentication"])

MAX_FAILED_LOGINS = 5
LOCKOUT_MINUTES = 15


def _client_meta(request: Request) -> tuple[str | None, str | None]:
    ip = request.client.host if request.client else None
    return ip, request.headers.get("user-agent")


def _issue_tokens(db: Session, user: User, request: Request) -> TokenResponse:
    ip, user_agent = _client_meta(request)
    access = create_access_token(user.id, user.token_version or 0)
    raw_refresh, refresh_hash = generate_refresh_token()
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=refresh_hash,
            expires_at=datetime.now(timezone.utc)
            + timedelta(days=settings.refresh_token_expire_days),
            ip_address=ip,
            user_agent=user_agent,
        )
    )
    db.flush()
    return TokenResponse(
        access_token=access,
        refresh_token=raw_refresh,
        expires_in_minutes=settings.access_token_expire_minutes,
    )


def _create_auth_token(
    db: Session, user: User, purpose: str, expires_hours: int
) -> str:
    raw, token_hash = generate_one_time_token()
    db.add(
        AuthToken(
            user_id=user.id,
            purpose=purpose,
            token_hash=token_hash,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=expires_hours),
        )
    )
    db.flush()
    return raw


def _revoke_all_refresh_tokens(db: Session, user_id: int) -> None:
    tokens = db.scalars(
        select(RefreshToken).where(
            RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None)
        )
    ).all()
    now = datetime.now(timezone.utc)
    for token in tokens:
        token.revoked_at = now


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register_user(data: UserRegister, request: Request, db: Session = Depends(get_db)):
    existing = db.scalar(select(User).where(User.email == data.email))
    if existing:
        raise HTTPException(status_code=409, detail="Email already registered")

    user = User(
        first_name=data.first_name,
        last_name=data.last_name,
        email=data.email,
        hashed_password=hash_password(data.password),
    )
    db.add(user)
    db.flush()

    token = _create_auth_token(db, user, "email_verification", expires_hours=24)
    notify(
        db, user,
        type="welcome",
        title="Welcome to PaySplit",
        body=(
            f"Hi {user.first_name}, welcome to PaySplit. Please verify your email "
            f"using this token (valid 24 hours): {token}"
        ),
    )
    log_action(db, action="user.registered", user_id=user.id,
               ip_address=_client_meta(request)[0])
    db.commit()
    db.refresh(user)

    response = {
        "message": "Registration successful. Please verify your email to continue.",
        "user_id": user.id,
        "email": user.email,
    }
    if not settings.is_production:
        # Sandbox/dev convenience so the flow can be exercised without an
        # inbox. Never present in production.
        response["dev_verification_token"] = token
    return response


@router.post("/login", response_model=TokenResponse)
def login_user(data: UserLogin, request: Request, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == data.email))
    if user is None:
        dummy_verify(data.password)  # constant-time response
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    now = datetime.now(timezone.utc)
    if user.locked_until and user.locked_until > now:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Account temporarily locked due to repeated failed logins. Try again later.",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Account is disabled"
        )

    if not verify_password(data.password, user.hashed_password):
        user.failed_login_count += 1
        if user.failed_login_count >= MAX_FAILED_LOGINS:
            user.locked_until = now + timedelta(minutes=LOCKOUT_MINUTES)
            user.failed_login_count = 0
        log_action(db, action="auth.login_failed", user_id=user.id,
                   ip_address=_client_meta(request)[0])
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = now
    tokens = _issue_tokens(db, user, request)
    log_action(db, action="auth.login", user_id=user.id,
               ip_address=_client_meta(request)[0])
    db.commit()
    return tokens


@router.post("/refresh", response_model=TokenResponse)
def refresh_tokens(data: RefreshRequest, request: Request, db: Session = Depends(get_db)):
    token_hash = sha256_hash(data.refresh_token)
    stored = db.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == token_hash)
    )
    if stored is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token"
        )
    now = datetime.now(timezone.utc)
    if stored.revoked_at is not None:
        # Reuse of a revoked token suggests theft: revoke the whole family.
        _revoke_all_refresh_tokens(db, stored.user_id)
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token"
        )
    if stored.expires_at < now:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token expired"
        )

    user = db.get(User, stored.user_id)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token"
        )

    stored.revoked_at = now  # rotation: old token dies, new one is issued
    tokens = _issue_tokens(db, user, request)
    db.commit()
    return tokens


@router.post("/logout")
def logout(data: RefreshRequest, db: Session = Depends(get_db)):
    stored = db.scalar(
        select(RefreshToken).where(
            RefreshToken.token_hash == sha256_hash(data.refresh_token)
        )
    )
    if stored is not None and stored.revoked_at is None:
        stored.revoked_at = datetime.now(timezone.utc)
        db.commit()
    return {"message": "Logged out successfully"}


@router.get("/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)):
    return current_user


@router.patch("/me", response_model=UserResponse)
def update_profile(
    data: ProfileUpdate,
    current_user: User = Depends(require_email_verified),
    db: Session = Depends(get_db),
):
    updates = data.model_dump(exclude_unset=True)
    for field, value in updates.items():
        setattr(current_user, field, value)
    log_action(db, action="profile.updated", user_id=current_user.id,
               details={"fields": list(updates.keys())})
    db.commit()
    db.refresh(current_user)
    return current_user


@router.post("/verify-email")
def verify_email(data: VerifyEmailRequest, db: Session = Depends(get_db)):
    token = db.scalar(
        select(AuthToken).where(
            AuthToken.token_hash == sha256_hash(data.token),
            AuthToken.purpose == "email_verification",
            AuthToken.used_at.is_(None),
        )
    )
    if token is None or token.expires_at < datetime.now(timezone.utc):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired verification token",
        )
    user = db.get(User, token.user_id)
    token.used_at = datetime.now(timezone.utc)
    user.email_verified = True
    notify(
        db, user,
        type="email_verified",
        title="Email verified",
        body="Your email has been verified. You can now complete your profile setup.",
    )
    db.commit()
    return {"message": "Email verified successfully"}


@router.post("/resend-verification")
def resend_verification(data: PasswordResetRequest, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == data.email))
    if user is not None and not user.email_verified:
        token = _create_auth_token(db, user, "email_verification", expires_hours=24)
        notify(
            db, user,
            type="email_verification",
            title="Verify your email",
            body=f"Please verify your email using this token (valid 24 hours): {token}",
        )
        db.commit()
    # Generic response: never reveal whether the email exists.
    return {"message": "If an unverified account exists for that email, a new verification message has been sent."}


@router.post("/forgot-password")
def forgot_password(data: PasswordResetRequest, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == data.email))
    if user is not None and user.is_active:
        token = _create_auth_token(db, user, "password_reset", expires_hours=1)
        notify(
            db, user,
            type="password_reset",
            title="Password reset requested",
            body=(
                "A password reset was requested for your account. Use this token "
                f"(valid 1 hour): {token}. If you did not request this, ignore this message."
            ),
        )
        db.commit()
    return {"message": "If an account exists for that email, a password reset message has been sent."}


@router.post("/reset-password")
def reset_password(data: PasswordResetConfirm, db: Session = Depends(get_db)):
    token = db.scalar(
        select(AuthToken).where(
            AuthToken.token_hash == sha256_hash(data.token),
            AuthToken.purpose == "password_reset",
            AuthToken.used_at.is_(None),
        )
    )
    if token is None or token.expires_at < datetime.now(timezone.utc):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset token",
        )
    user = db.get(User, token.user_id)
    token.used_at = datetime.now(timezone.utc)
    user.hashed_password = hash_password(data.new_password)
    user.token_version = (user.token_version or 0) + 1
    user.failed_login_count = 0
    user.locked_until = None
    _revoke_all_refresh_tokens(db, user.id)
    log_action(db, action="auth.password_reset", user_id=user.id)
    notify(
        db, user,
        type="password_changed",
        title="Password changed",
        body="Your password was changed successfully. All sessions have been signed out.",
    )
    db.commit()
    return {"message": "Password reset successfully. Please sign in again."}


@router.post("/change-password")
def change_password(
    data: ChangePasswordRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_password(data.current_password, current_user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect"
        )
    current_user.hashed_password = hash_password(data.new_password)
    current_user.token_version = (current_user.token_version or 0) + 1
    _revoke_all_refresh_tokens(db, current_user.id)
    log_action(db, action="auth.password_changed", user_id=current_user.id)
    db.commit()
    return {"message": "Password changed successfully. Please sign in again."}
