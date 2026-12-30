"""
Encrypts sensitive text fields with the key in HCMS_FIELD_KEY (.env).

New values use AES-256-GCM: a 256-bit key derived from HCMS_FIELD_KEY with HKDF, a fresh random 96-bit nonce per
value, and authenticated data so tampering is detected. Values written before this change used Fernet
(AES-128-CBC with HMAC); those still decrypt, so nothing needs re-encrypting at once.
"""
import base64
import binascii
import hashlib
import hmac
import logging
import os

from cryptography.exceptions import InvalidTag
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

logger = logging.getLogger(__name__)
KEY_ENV = "HCMS_FIELD_KEY"
GCM_PREFIX = "gcm1:"
_GCM_INFO = b"hcms-field-aes-256-gcm-v1"
_GCM_AAD = b"hcms-field"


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


def _gcm_key():
    """The 256-bit AES key for new values, derived from HCMS_FIELD_KEY. None when the key is missing or invalid."""
    key = os.environ.get(KEY_ENV, "").strip()
    if not key:
        return None
    try:
        raw = base64.urlsafe_b64decode(key.encode())
    except (binascii.Error, ValueError):
        logger.error("%s is not a valid key.", KEY_ENV)
        return None
    if len(raw) != 32:
        logger.error("%s must decode to 32 bytes.", KEY_ENV)
        return None
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=_GCM_INFO).derive(raw)


def encrypt_text(value):
    """Raises EncryptionUnavailable when the key is missing. Callers must not store plain text instead."""
    if not value:
        return ""
    key = _gcm_key()
    if key is None:
        raise EncryptionUnavailable(f"{KEY_ENV} is not set in .env.")
    nonce = os.urandom(12)
    sealed = AESGCM(key).encrypt(nonce, str(value).encode(), _GCM_AAD)
    return GCM_PREFIX + base64.urlsafe_b64encode(nonce + sealed).decode()


def decrypt_text(token):
    if not token:
        return ""
    if token.startswith(GCM_PREFIX):
        key = _gcm_key()
        if key is None:
            return ""
        try:
            blob = base64.urlsafe_b64decode(token[len(GCM_PREFIX):].encode())
            return AESGCM(key).decrypt(blob[:12], blob[12:], _GCM_AAD).decode()
        except (binascii.Error, ValueError, InvalidTag):
            logger.error("An encrypted field could not be decrypted. It may be damaged or the key changed.")
            return ""
    # Legacy Fernet values, written before AES-256-GCM.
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
