"""Background jobs for accounts. Payloads carry ids and URLs only, never tokens or
passwords (PRD §16.3): the reset token is made inside the task."""

from __future__ import annotations

from celery import shared_task
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.utils import timezone

from apps.shared.identity.models import User, UserSession

_SUBJECTS = {
    "reset": "Reset your Restaurant OS password",
    "invite": "You've been added to Restaurant OS: set your password",
}

_BODIES = {
    "reset": (
        "Someone asked to reset the password for {email}.\n\n"
        "Choose a new password here (the link works once, for 30 minutes):\n{link}\n\n"
        "If this wasn't you, ignore this email; your password stays the same."
    ),
    "invite": (
        "You've been given access to Restaurant OS at {base_url} as {email}.\n\n"
        "Set your password here (the link works once, for 30 minutes):\n{link}\n\n"
        "If the link has expired, use 'Forgot password' on the login page."
    ),
}


@shared_task(name="identity.send_password_email")
def send_password_email(user_id: int, base_url: str, kind: str) -> None:
    """Email a set-password link. ``kind`` is "reset" or "invite"."""
    user = User.objects.get(pk=user_id)
    token = default_token_generator.make_token(user)
    link = f"{base_url}/reset-password?uid={user.public_id}&token={token}"
    send_mail(
        _SUBJECTS[kind],
        _BODIES[kind].format(email=user.email, link=link, base_url=base_url),
        None,  # DEFAULT_FROM_EMAIL
        [user.email],
    )


@shared_task(name="identity.clear_expired_sessions")
def clear_expired_sessions() -> int:
    """Delete expired session rows (ADR 0003). Scheduled daily by Celery Beat."""
    deleted, _ = UserSession.objects.filter(expire_date__lt=timezone.now()).delete()
    return deleted
