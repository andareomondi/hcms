"""Licence history is read-only: a key is never edited or deleted once installed."""
from hospital_system.admin_helpers import register_readonly

from .models import InstalledLicence

register_readonly(InstalledLicence)
