"""Admin registrations. Clinical and audit records are read-only; catalogues are editable."""
from hospital_system.admin_helpers import register_config, register_readonly
from .models import (AuthorisedBrowser, BackupCode, DemoModeGrant, EmailOTP, EmergencyAllowance, EmergencyPass,
                     OTPEnrolment)

register_readonly(AuthorisedBrowser)
register_readonly(BackupCode)
register_readonly(EmailOTP)
register_readonly(EmergencyAllowance)
register_readonly(EmergencyPass)
register_readonly(OTPEnrolment)
register_readonly(DemoModeGrant)
