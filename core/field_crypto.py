"""Encrypts small sensitive text fields (such as a national ID) with the key in HCMS_FIELD_KEY (.env)."""
import hashlib
import hmac
import logging
import os

from cryptography.fernet import Fernet, InvalidToken

logger = logging.getLogger(__name__)
KEY_ENV = "HCMS_FIELD_KEY"


class EncryptionUnavailable(Exception):
    pass


def _fernet():
    key = os.environ.get(KEY_ENV, "").strip()
    if not key:
        return None
    try:
        return Fernet(key.encode())
    except (ValueError, TypeError):
        logger.error("%s is not a valid Fernet key.", KEY_ENV)
        return None


def encrypt_text(value):
    """Raises EncryptionUnavailable when the key is missing. Callers must not store plain text instead."""
    if not value:
        return ""
    fernet = _fernet()
    if fernet is None:
        raise EncryptionUnavailable(f"{KEY_ENV} is not set in .env.")
    return fernet.encrypt(str(value).encode()).decode()


def decrypt_text(token):
    if not token:
        return ""
    fernet = _fernet()
    if fernet is None:
        return ""
    try:
        return fernet.decrypt(token.encode()).decode()
    except InvalidToken:
        return ""


def index_key():
    """A key separate from the Fernet key, used only to build lookup indexes (HMAC). Raises when unset."""
    key = os.environ.get(KEY_ENV, "").strip()
    if not key:
        raise EncryptionUnavailable(f"{KEY_ENV} is not set in .env.")
    return hmac.new(key.encode(), b"hcms-identifier-index", hashlib.sha256).digest()
