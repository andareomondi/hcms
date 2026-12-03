"""
The one place the system sends email.

Delivery follows the EMAIL section of rules/rules.py (mode, relay host, port, sign-in address, from
address), which can be changed from the Settings page. In smtp mode the password of the mail account
is read from the MailCredential row, where it is stored encrypted with the key in the HCMS_FIELD_KEY
environment variable. Nothing is hardcoded. If smtp mode cannot run (no host, no address, no password,
or no key), mail goes to the console instead, and a warning is logged.
"""
import logging
import os

from cryptography.fernet import Fernet, InvalidToken
from django.core.mail import EmailMessage, get_connection

import rules

from .models import MailCredential

logger = logging.getLogger(__name__)
KEY_ENV = "HCMS_FIELD_KEY"
CONSOLE = "django.core.mail.backends.console.EmailBackend"
SMTP = "django.core.mail.backends.smtp.EmailBackend"


class EmailConfigError(Exception):
    """A setting that must be fixed before the password can be saved."""


def _fernet():
    key = os.environ.get(KEY_ENV, "").strip()
    if not key:
        return None
    try:
        return Fernet(key.encode())
    except (ValueError, TypeError):
        logger.warning("%s is set but is not a valid Fernet key.", KEY_ENV)
        return None


def key_is_set():
    return _fernet() is not None


def store_password(plain, user):
    """Encrypts and saves the mail account password. The plain value is never stored."""
    fernet = _fernet()
    if fernet is None:
        raise EmailConfigError(f"Set the {KEY_ENV} environment variable on the server before saving a password.")
    token = fernet.encrypt(plain.encode()).decode()
    MailCredential.objects.update_or_create(pk=1, defaults={"password_enc": token, "updated_by": user})


SMTP_PASSWORD_ENV = "HCMS_SMTP_PASSWORD"


def has_password():
    if os.environ.get(SMTP_PASSWORD_ENV, "").strip():
        return True
    row = MailCredential.objects.filter(pk=1).first()
    return bool(row and row.password_enc)


def _saved_password():
    """The SMTP password comes from .env when set (preferred). The stored copy is the fallback."""
    from_env = os.environ.get(SMTP_PASSWORD_ENV, "").strip()
    if from_env:
        return from_env
    row = MailCredential.objects.filter(pk=1).first()
    fernet = _fernet()
    if not row or not row.password_enc or fernet is None:
        return None
    try:
        return fernet.decrypt(row.password_enc.encode()).decode()
    except InvalidToken:
        logger.warning("The saved mail password cannot be decrypted with the current %s.", KEY_ENV)
        return None


def mode_in_effect():
    """'smtp' only when every part is present. Otherwise 'console', and the reason is returned."""
    cfg = rules.email_settings()
    if cfg["mode"] != "smtp":
        return "console", "Delivery mode is console."
    missing = []
    if not cfg["relay_host"]:
        missing.append("relay host")
    if not cfg["username"]:
        missing.append("sign-in address")
    if not has_password():
        missing.append("password")
    if not key_is_set():
        missing.append(f"{KEY_ENV} on the server")
    if missing:
        return "console", "SMTP is not ready (missing: " + ", ".join(missing) + "). Using the console."
    return "smtp", "Sending through the mail account."


def _connection(fail_silently=False):
    mode, reason = mode_in_effect()
    if mode == "console":
        if rules.email_settings()["mode"] == "smtp":
            logger.warning(reason)
        # Django's own backend: the console in development, the test outbox under test.
        return get_connection(fail_silently=fail_silently)
    cfg = rules.email_settings()
    return get_connection(backend=SMTP, host=cfg["relay_host"], port=cfg["relay_port"],
                          username=cfg["username"], password=_saved_password(), use_tls=True, timeout=20,
                          fail_silently=fail_silently)


def send(subject, body, recipients, *, fail_silently=False):
    recipients = [r for r in recipients if r]
    if not recipients:
        return 0
    cfg = rules.email_settings()
    sender = cfg["from_address"] or cfg["username"]
    message = EmailMessage(subject, body, sender, recipients, connection=_connection(fail_silently))
    return message.send()
