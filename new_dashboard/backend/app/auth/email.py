"""
Transactional Email Service behind a clean interface.

Implementations:
- ConsoleEmailBackend: development backend printing action links to stdout only when
  APP_ENV == 'development' (NEVER logs tokens, passwords, or secrets via Python logging).
- SMTPEmailBackend: production SMTP delivery using STARTTLS.

Privacy rules:
- Emails NEVER include passwords or personal data beyond the recipient's display name.
"""
import logging
import smtplib
import sys
from abc import ABC, abstractmethod
from email.message import EmailMessage
from typing import Callable, Optional

import anyio

from app.config.settings import settings
from app.core.masking import mask_email

logger = logging.getLogger("harvesthub.auth.email")


class EmailBackend(ABC):
    """Abstract email delivery interface."""

    @abstractmethod
    async def send_verification_email(self, *, to_email: str, full_name: str, verify_url: str) -> None:
        """Send email verification link (24h expiry)."""

    @abstractmethod
    async def send_already_registered_email(self, *, to_email: str, full_name: str) -> None:
        """Inform an existing user that a signup attempt used their email."""

    @abstractmethod
    async def send_password_reset_email(self, *, to_email: str, full_name: str, reset_url: str) -> None:
        """Send single-use 1h password reset link."""

    @abstractmethod
    async def send_admin_invite_email(self, *, to_email: str, invite_url: str) -> None:
        """Send single-use 48h admin invitation link to set password."""


class ConsoleEmailBackend(EmailBackend):
    """
    Development email backend.
    Logs only non-secret delivery confirmation via Python logging (masked recipient)
    and prints links to stdout when APP_ENV == 'development'.
    """

    def __init__(self, *, on_send: Optional[Callable[[dict], None]] = None) -> None:
        self._on_send = on_send

    def _emit(self, *, kind: str, to_email: str, subject: str, body: str, url: Optional[str] = None) -> None:
        masked = mask_email(to_email) or "***"
        logger.info("Email dispatched via ConsoleEmailBackend: kind=%s to=%s", kind, masked)
        if settings.APP_ENV == "development":
            sys.stdout.write(
                f"\n[DEV EMAIL:{kind}] To={to_email} Subject={subject}\n{body}\n"
            )
            sys.stdout.flush()
        if self._on_send is not None:
            self._on_send(
                {"kind": kind, "to_email": to_email, "subject": subject, "body": body, "url": url}
            )

    async def send_verification_email(self, *, to_email: str, full_name: str, verify_url: str) -> None:
        body = (
            f"Hello {full_name},\n\n"
            f"Verify your HarvestHub account within 24 hours:\n{verify_url}\n"
        )
        self._emit(
            kind="verify_email",
            to_email=to_email,
            subject="Verify your HarvestHub email",
            body=body,
            url=verify_url,
        )

    async def send_already_registered_email(self, *, to_email: str, full_name: str) -> None:
        login_url = f"{settings.FRONTEND_URL}/login"
        body = (
            f"Hello {full_name},\n\n"
            f"Someone attempted to sign up using this email. Your account already exists.\n"
            f"Sign in or reset your password at: {login_url}\n"
        )
        self._emit(
            kind="already_registered",
            to_email=to_email,
            subject="HarvestHub signup attempt",
            body=body,
            url=login_url,
        )

    async def send_password_reset_email(self, *, to_email: str, full_name: str, reset_url: str) -> None:
        body = (
            f"Hello {full_name},\n\n"
            f"Reset your HarvestHub password within 1 hour:\n{reset_url}\n"
        )
        self._emit(
            kind="password_reset",
            to_email=to_email,
            subject="Reset your HarvestHub password",
            body=body,
            url=reset_url,
        )

    async def send_admin_invite_email(self, *, to_email: str, invite_url: str) -> None:
        body = (
            "Hello,\n\n"
            "You have been invited as a HarvestHub administrator.\n"
            f"Set your password within 48 hours:\n{invite_url}\n"
        )
        self._emit(
            kind="admin_invite",
            to_email=to_email,
            subject="Your HarvestHub admin invitation",
            body=body,
            url=invite_url,
        )


class SMTPEmailBackend(EmailBackend):
    """Production SMTP email backend using STARTTLS in a worker thread."""

    def _send_sync(self, *, to_email: str, subject: str, body: str, kind: str) -> None:
        if not settings.SMTP_HOST or not settings.SMTP_FROM_EMAIL:
            raise RuntimeError("SMTP settings are not configured.")

        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = settings.SMTP_FROM_EMAIL
        msg["To"] = to_email
        msg.set_content(body)

        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as client:
            if settings.SMTP_USE_TLS:
                client.starttls()
            if settings.SMTP_USERNAME and settings.SMTP_PASSWORD:
                client.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD.get_secret_value())
            client.send_message(msg)

        logger.info(
            "Email sent via SMTPEmailBackend: kind=%s to=%s",
            kind,
            mask_email(to_email) or "***",
        )

    async def _send(self, *, to_email: str, subject: str, body: str, kind: str) -> None:
        await anyio.to_thread.run_sync(
            lambda: self._send_sync(to_email=to_email, subject=subject, body=body, kind=kind)
        )

    async def send_verification_email(self, *, to_email: str, full_name: str, verify_url: str) -> None:
        body = (
            f"Hello {full_name},\n\n"
            f"Please verify your HarvestHub email within 24 hours using the link below:\n"
            f"{verify_url}\n"
        )
        await self._send(
            to_email=to_email,
            subject="Verify your HarvestHub email",
            body=body,
            kind="verify_email",
        )

    async def send_already_registered_email(self, *, to_email: str, full_name: str) -> None:
        body = (
            f"Hello {full_name},\n\n"
            f"A signup attempt used your email address, which is already registered.\n"
            f"You can sign in or reset your password at {settings.FRONTEND_URL}/login.\n"
        )
        await self._send(
            to_email=to_email,
            subject="HarvestHub account notice",
            body=body,
            kind="already_registered",
        )

    async def send_password_reset_email(self, *, to_email: str, full_name: str, reset_url: str) -> None:
        body = (
            f"Hello {full_name},\n\n"
            f"Use this single-use link within 1 hour to reset your password:\n"
            f"{reset_url}\n"
        )
        await self._send(
            to_email=to_email,
            subject="Reset your HarvestHub password",
            body=body,
            kind="password_reset",
        )

    async def send_admin_invite_email(self, *, to_email: str, invite_url: str) -> None:
        body = (
            "Hello,\n\n"
            "You have been invited to join HarvestHub as an administrator.\n"
            f"Set your password within 48 hours:\n{invite_url}\n"
        )
        await self._send(
            to_email=to_email,
            subject="HarvestHub administrator invitation",
            body=body,
            kind="admin_invite",
        )


def create_email_backend() -> EmailBackend:
    if settings.EMAIL_BACKEND == "smtp":
        return SMTPEmailBackend()
    return ConsoleEmailBackend()
