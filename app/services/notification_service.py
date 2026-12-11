"""Transactional notifications: in-app records + email.

Email is sent via SMTP when configured; otherwise it is logged (sandbox
mode) so the flow remains fully exercisable without credentials.
Sensitive identity/account data is never included in notifications.
"""

import logging
import smtplib
from email.message import EmailMessage

from sqlalchemy.orm import Session

from app.config import settings
from app.models.platform import Notification
from app.models.user import User

logger = logging.getLogger("paysplit.notifications")


def _send_email(to: str, subject: str, body: str) -> bool:
    if not settings.smtp_enabled:
        logger.info("email (sandbox, not sent) to=%s subject=%s", to, subject)
        return False
    try:
        msg = EmailMessage()
        msg["From"] = settings.smtp_from
        msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(body)
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
            if settings.smtp_tls:
                smtp.starttls()
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(msg)
        return True
    except Exception:
        logger.exception("failed to send email to=%s subject=%s", to, subject)
        return False


def notify(
    db: Session,
    user: User,
    *,
    type: str,
    title: str,
    body: str,
    send_email: bool = True,
) -> Notification:
    notification = Notification(
        user_id=user.id, type=type, title=title, body=body
    )
    db.add(notification)
    email_sent = False
    if send_email and user.notify_email:
        email_sent = _send_email(user.email, f"[PaySplit] {title}", body)
    notification.email_sent = email_sent
    return notification
