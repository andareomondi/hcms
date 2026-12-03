"""Client IP addresses are stored encrypted in the audit log (key: HCMS_FIELD_KEY in .env).

They are shown masked by default. Revealing one is an explicit action and is itself audited.
"""
import ipaddress
import logging
import os

from cryptography.fernet import Fernet, InvalidToken

logger = logging.getLogger(__name__)
KEY_ENV = "HCMS_FIELD_KEY"


def _fernet():
    key = os.environ.get(KEY_ENV, "").strip()
    if not key:
        return None
    try:
        return Fernet(key.encode())
    except (ValueError, TypeError):
        logger.error("%s is not a valid Fernet key.", KEY_ENV)
        return None


def encrypt_ip(ip):
    """Returns an encrypted token, or '' when there is no IP or no key (the IP is then not stored)."""
    if not ip:
        return ""
    fernet = _fernet()
    if fernet is None:
        logger.error("IP not stored: %s is not set.", KEY_ENV)
        return ""
    return fernet.encrypt(str(ip).encode()).decode()


def decrypt_ip(token):
    if not token:
        return ""
    fernet = _fernet()
    if fernet is None:
        return ""
    try:
        return fernet.decrypt(token.encode()).decode()
    except InvalidToken:
        return ""


def mask_ip(ip):
    """Hides all but the last part of an address, for example 10.0.0.42 -> ***.***.***.42"""
    try:
        version = ipaddress.ip_address(ip).version
    except ValueError:
        return "hidden"
    if version == 4:
        return "***.***.***." + ip.split(".")[-1]
    return "****:****:…:" + ip.split(":")[-1]
