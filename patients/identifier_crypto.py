"""Storage rules for patient identifiers.

NATIONAL_ID is encrypted at rest. Its lookup index is a keyed HMAC of the normalised number, so exact
matches (duplicate check, registration, search by the full number) still work without storing the number
in clear. Partial searches on a national ID are not possible by design.
Other kinds (birth certificate, passport, ...) are stored and indexed as before.
"""
import re

from core.field_crypto import EncryptionUnavailable, decrypt_text, encrypt_text, index_key

ENCRYPTED_KINDS = {"NATIONAL_ID"}
UNAVAILABLE_TEXT = "[encrypted: key unavailable]"


def _normalise(value):
    return re.sub(r"[^A-Za-z0-9]", "", value or "").upper()


def index_for(kind, value):
    norm = _normalise(value)
    if not norm:
        return ""
    if kind in ENCRYPTED_KINDS:
        import hmac
        import hashlib
        mac = hmac.new(index_key(), f"{kind}:{norm}".encode(), hashlib.sha256).hexdigest()
        return "h1:" + mac
    return norm


def stored_value(kind, value):
    value = (value or "").strip()
    if kind in ENCRYPTED_KINDS:
        return encrypt_text(value)  # raises EncryptionUnavailable when the key is missing
    return value


def shown_value(kind, stored):
    if kind in ENCRYPTED_KINDS:
        if not stored:
            return ""
        return decrypt_text(stored) or UNAVAILABLE_TEXT
    return stored or ""
