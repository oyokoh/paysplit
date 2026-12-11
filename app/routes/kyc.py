from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.user import User
from app.schemas.kyc import KYCStatusResponse, KYCVerifyRequest
from app.security.dependencies import require_email_verified
from app.services.account_service import provision_salary_account
from app.services.audit_service import log_action
from app.services.kyc_service import get_kyc_provider
from app.services.notification_service import notify

router = APIRouter(prefix="/kyc", tags=["KYC"])

_NEXT_STEPS = {
    "not_started": "Submit your NIN or BVN to start identity verification.",
    "in_progress": "Complete the verification step to continue.",
    "pending": "Your verification is being processed. Please check back shortly.",
    "action_required": "Action required: please resubmit your verification details.",
    "approved": "Identity verified. Your salary account is ready.",
    "rejected": "Verification was not successful. Please try again with correct details.",
}


@router.get("/status", response_model=KYCStatusResponse)
def kyc_status(current_user: User = Depends(require_email_verified)):
    return KYCStatusResponse(
        kyc_status=current_user.kyc_status,
        kyc_tier=current_user.kyc_tier,
        nin_last4=current_user.nin_last4,
        bvn_last4=current_user.bvn_last4,
        liveness_status=current_user.liveness_status,
        salary_account_status=current_user.salary_account_status,
        next_step=_NEXT_STEPS.get(current_user.kyc_status, "Complete verification."),
    )


@router.post("/verify")
def verify_kyc(
    data: KYCVerifyRequest,
    request: Request,
    current_user: User = Depends(require_email_verified),
    db: Session = Depends(get_db),
):
    if current_user.kyc_status == "approved":
        return {"message": "Identity already verified", "kyc_status": "approved"}
    if not current_user.country_code or not current_user.phone_number:
        raise HTTPException(
            status_code=422,
            detail="Complete profile setup (country and phone number) before KYC",
        )

    current_user.kyc_status = "in_progress"
    db.flush()

    provider = get_kyc_provider()
    result = provider.verify_nigerian_id(
        identifier_type=data.identifier_type,
        identifier=data.identifier,
        liveness_check_id=data.liveness_check_id,
    )

    # Only the last 4 digits are ever stored.
    if data.identifier_type == "nin":
        current_user.nin_last4 = data.identifier[-4:]
    else:
        current_user.bvn_last4 = data.identifier[-4:]
    current_user.kyc_provider_ref = result.provider_reference
    current_user.liveness_status = result.liveness_status

    ip = request.client.host if request.client else None
    if result.approved:
        current_user.kyc_status = "approved"
        current_user.kyc_tier = 1
        provision_salary_account(db, current_user)
        notify(
            db, current_user,
            type="kyc_result",
            title="Identity verified",
            body=(
                "Your identity verification was approved. Your dedicated salary "
                f"account ({current_user.salary_account_number}) is now active."
            ),
        )
        log_action(db, action="kyc.approved", user_id=current_user.id,
                   details={"provider": result.provider}, ip_address=ip)
        db.commit()
        return {
            "message": "Identity verification approved",
            "kyc_status": "approved",
            "kyc_tier": 1,
            "salary_account_number": current_user.salary_account_number,
            "salary_bank_name": current_user.salary_bank_name,
            "provider": result.provider,
        }

    current_user.kyc_status = "rejected"
    notify(
        db, current_user,
        type="kyc_result",
        title="Identity verification not successful",
        body=result.message,
    )
    log_action(db, action="kyc.rejected", user_id=current_user.id,
               details={"provider": result.provider}, ip_address=ip)
    db.commit()
    raise HTTPException(status_code=422, detail=result.message)
