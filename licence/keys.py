"""
Licence tokens: signed by the vendor, checked offline by each hospital's install. See docs/licence.md.
"""
import base64
import json
import os
import sys
import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from django.conf import settings

GRACE_DAYS = 3
WARN_DAYS = 7
PREFIX = "v1."

ACTIVE, GRACE, READ_ONLY, LOCKED = "ACTIVE", "GRACE", "READ_ONLY", "LOCKED"


class LicenceError(Exception):
    """The token is malformed, the signature is wrong, or its contents are not valid."""


@dataclass
class Licence:
    hospital: str
    expires: date
    max_users: int
    modules: list = field(default_factory=list)
    issued: date | None = None
    id: str = ""


@dataclass
class Status:
    state: str
    licence: Licence | None
    message: str
    days_left: int | None = None  # negative after expiry


def _b64e(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _b64d(text):
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except Exception as exc:
        raise LicenceError("The licence is damaged.") from exc


def make_token(private_key: Ed25519PrivateKey, *, hospital, expires, max_users, modules=(), issued=None):
    payload = {
        "hospital": hospital, "expires": expires.isoformat(), "max_users": int(max_users),
        "modules": sorted(modules), "issued": (issued or date.today()).isoformat(), "id": str(uuid.uuid4()),
    }
    body = _b64e(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode())
    signature = private_key.sign(body.encode())
    return f"{PREFIX}{body}.{_b64e(signature)}"


def verify_token(token: str, public_key_b64: str) -> Licence:
    """Returns the licence, or raises LicenceError if the signature or contents do not check out."""
    token = (token or "").strip()
    if not token.startswith(PREFIX) or token.count(".") != 2:
        raise LicenceError("This is not a licence key.")
    _, body, signature = token.split(".")
    try:
        public_key = Ed25519PublicKey.from_public_bytes(_b64d(public_key_b64))
        public_key.verify(_b64d(signature), body.encode())
    except (InvalidSignature, ValueError) as exc:
        raise LicenceError("The licence signature does not match. It may have been changed.") from exc
    try:
        data = json.loads(_b64d(body))
        return Licence(
            hospital=str(data["hospital"]).strip(), expires=date.fromisoformat(data["expires"]),
            max_users=int(data["max_users"]), modules=list(data.get("modules", [])),
            issued=date.fromisoformat(data["issued"]) if data.get("issued") else None, id=str(data.get("id", "")))
    except (KeyError, TypeError, ValueError) as exc:
        raise LicenceError("The licence contents are not valid.") from exc


KEY_FILENAME = "hcms-signing.pem"


def key_directory() -> Path:
    """
    Where the vendor's signing key lives. It is always outside the project folder, in the user's own
    configuration area. Linux is the main platform; macOS and Windows use their usual locations.
    """
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "hcms" / "licence"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "hcms" / "licence"
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "hcms" / "licence"


def key_path() -> Path:
    return key_directory() / KEY_FILENAME


def load_private_key(pem: bytes) -> Ed25519PrivateKey:
    key = serialization.load_pem_private_key(pem, password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise LicenceError("The signing key must be an Ed25519 key.")
    return key


def public_key_b64(private_key: Ed25519PrivateKey) -> str:
    raw = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)
    return _b64e(raw)


def configured_public_key():
    return getattr(settings, "LICENCE_PUBLIC_KEY", "") or ""


def status_for(licence: Licence | None, today: date | None = None, *, load_error: str = "") -> Status:
    """The state the install is in on the given day. Pure: no database or clock access."""
    today = today or date.today()
    if licence is None:
        return Status(LOCKED, None, load_error or "No licence is installed. Ask the vendor for a licence key.")
    days_left = (licence.expires - today).days
    if days_left >= 0:
        message = ""
        if days_left <= WARN_DAYS:
            message = (f"The licence expires on {licence.expires:%d %b %Y}, in {days_left} day(s). "
                       "Renew it before then to avoid read-only mode.")
        return Status(ACTIVE, licence, message, days_left)
    if today <= licence.expires + timedelta(days=GRACE_DAYS):
        return Status(GRACE, licence, f"The licence expired on {licence.expires:%d %b %Y}. "
                      f"The system stays fully usable for {GRACE_DAYS} days after expiry. Renew it now.",
                      days_left)
    return Status(READ_ONLY, licence, f"The licence expired on {licence.expires:%d %b %Y}. "
                  "The system is read-only until it is renewed. Records can be viewed but not changed, "
                  "printed or exported.", days_left)


def current_status(today: date | None = None) -> Status:
    """The install's state now, from the latest installed licence. Locked if the key is missing or fails."""
    from .models import InstalledLicence

    public_key = configured_public_key()
    row = InstalledLicence.objects.order_by("-installed_at").first()
    if row is None:
        return status_for(None, today)
    try:
        licence = verify_token(row.token, public_key)
    except LicenceError as exc:
        return status_for(None, today, load_error=f"The installed licence failed its check: {exc}")
    return status_for(licence, today)
