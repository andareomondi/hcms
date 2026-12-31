"""
Deployment settings only. Behaviour rules (registration, shifts, roles, email relay)
live in rules/rules.py and must not be added here.
"""
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from django.core.exceptions import ImproperlyConfigured

import rules  # the single rules file; read here for start-up values only

BASE_DIR = Path(__file__).resolve().parent.parent
# Load .env from the project root, if present. Real environment variables take precedence.
load_dotenv(BASE_DIR / ".env")


def env_required(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise ImproperlyConfigured(f"Set {name} in your .env file (see .env.example).")
    return value


def env_bool(name, default=False):
    return os.environ.get(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def env_int(name, default=0):
    return int(os.environ.get(name, str(default)).strip())


def env_list(name):
    return [v.strip() for v in os.environ.get(name, "").split(",") if v.strip()]


SECRET_KEY = env_required("DJANGO_SECRET_KEY")
DEBUG = env_bool("DJANGO_DEBUG", default=False)
# Hard switch: False on any server real users reach. When True, rules.py (REGISTRATION) still decides.
ALLOW_STAFF_REGISTRATION = env_bool("ALLOW_STAFF_REGISTRATION", default=False)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS")
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")

INSTALLED_APPS = [
    "licence",
    "django.contrib.admin",
    "simple_history",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.postgres",
    "dbbackup",
    "django_apscheduler",
    "core",
    "staff",
    "clocking",
    "dashboards",
    "notifications",
    "patients",
    "triage",
    "billing",
    "doctors_portal",
    "lab",
    "pharmacy",
    "radiology",
    "wards",
    "maternity",
    "nursing",
    "surgery",
    "claims",
    "administration",
    "access",
    "handbook",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "access.middleware.BrowserAuthorisationMiddleware",
    "licence.middleware.LicenceMiddleware",
    "access.demo_mode.DemoModeAuditMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "hospital_system.urls"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [BASE_DIR / "templates"],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
        "licence.context.licence_banner",
        "hospital_system.context_processors.permissions",
        "notifications.context_processors.notifications",
    ]},
}]
WSGI_APPLICATION = "hospital_system.wsgi.application"

# PostgreSQL only. The rebuild uses its own database and must never point at the legacy one.
DB_NAME = env_required("DB_NAME")
LEGACY_DB_NAMES = {"hospital_cms"}
if DB_NAME in LEGACY_DB_NAMES:
    raise ImproperlyConfigured(
        f"DB_NAME={DB_NAME!r} is the legacy database and must not be used by the rebuild. "
        "Set DB_NAME to a new name, such as hcms_rebuild.")
DATABASES = {"default": {
    "ENGINE": "django.db.backends.postgresql",
    "NAME": DB_NAME,
    "USER": env_required("DB_USER"),
    "PASSWORD": env_required("DB_PASSWORD"),
    "HOST": env_required("DB_HOST"),
    "PORT": env_required("DB_PORT"),
}}

AUTH_USER_MODEL = "staff.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
     "OPTIONS": {"min_length": rules.password_min_length()}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]
LOGIN_URL = "staff:login"

LANGUAGE_CODE = "en-us"
TIME_ZONE = "Africa/Nairobi"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

SESSION_COOKIE_SECURE = env_bool("DJANGO_SESSION_COOKIE_SECURE", default=False)
CSRF_COOKIE_SECURE = env_bool("DJANGO_CSRF_COOKIE_SECURE", default=False)
# HTTPS and HSTS (see .env.example for the values per environment)
SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT", default=False)
SECURE_HSTS_SECONDS = env_int("DJANGO_SECURE_HSTS_SECONDS", default=0)
SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS", default=False)
SECURE_HSTS_PRELOAD = env_bool("DJANGO_SECURE_HSTS_PRELOAD", default=False)
SESSION_COOKIE_AGE = 60 * 60  # 1 hour idle limit; the warning appears 5 minutes before
SESSION_SAVE_EVERY_REQUEST = True  # any request (including the ping) extends the idle window
SESSION_EXPIRE_AT_BROWSER_CLOSE = True

from rules import email_settings  # noqa: E402

# Mail is sent by core/mail.py, which reads the EMAIL rules and the saved credentials at send time.
# This is Django's default for anything that bypasses it (the console, in development).
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"

# Licence: the vendor's Ed25519 public key (base64). Enforcement is on only when this is set. A production
# install must set HCMS_LICENCE_PUBLIC_KEY. See docs/licence.md.
LICENCE_PUBLIC_KEY = os.environ.get("HCMS_LICENCE_PUBLIC_KEY", "")
# The test suite does not install a licence, so it runs with enforcement off. tests/test_licence.py switches it
# on for its own checks with override_settings. Without this, a key in .env would lock every test page (HTTP 423).
if sys.argv[1:2] == ["test"]:
    LICENCE_PUBLIC_KEY = ""
DEFAULT_FROM_EMAIL = email_settings()["from_address"] or "hcms@hospital.local"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Database backups (cron job "daily_db_backup"). Written to data_backups/, which is git-ignored.
DBBACKUP_HOSTNAME = os.environ.get("DBBACKUP_HOSTNAME", "hcms_rebuild")
DBBACKUP_CLEANUP_KEEP = rules.schedule_setting("backup_keep")
# Backup folder. Set HCMS_BACKUP_DIR to a folder outside the project (and off shared drives) in production.
HCMS_BACKUP_DIR = os.environ.get("HCMS_BACKUP_DIR", "").strip() or str(BASE_DIR / "data_backups")
STORAGES["dbbackup"] = {
    "BACKEND": "django.core.files.storage.FileSystemStorage",
    "OPTIONS": {"location": HCMS_BACKUP_DIR},
}
# Backups are encrypted to this GPG public key (the hospital holds the private key, offline).
# Without it, the daily job refuses to write a backup outside DEBUG. See docs/backup-restore.md.
HCMS_BACKUP_GPG_RECIPIENT = os.environ.get("HCMS_BACKUP_GPG_RECIPIENT", "").strip()
DBBACKUP_GPG_RECIPIENT = HCMS_BACKUP_GPG_RECIPIENT or None
DBBACKUP_GPG_ALWAYS_TRUST = False

# The scheduler (cron jobs) starts with the web process. Set to false for one-off management commands
# or on any extra worker that should not run jobs.
SCHEDULER_ENABLED = env_bool("SCHEDULER_ENABLED", default=True)


# Browser authorisation (legacy behaviour). Off only while the test runner is running.
BROWSER_AUTHORISATION_ENFORCED = not (len(sys.argv) > 1 and sys.argv[1] == "test")
# Trust X-Forwarded-For only behind a proxy the operator declares with HCMS_TRUST_PROXY=1.
TRUST_X_FORWARDED_FOR = env_bool("HCMS_TRUST_PROXY", default=False)

# Uploaded staff documents. They are never served directly: see staff.views.document_download.
MEDIA_ROOT = BASE_DIR / "private_media"
MEDIA_URL = None
