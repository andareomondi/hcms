"""Admin registrations. Clinical and audit records are read-only; catalogues are editable."""
from hospital_system.admin_helpers import register_config, register_readonly
from .models import Admission, Bed, BedDay, BedStatusLog, BedType, Transfer, Ward

register_readonly(Admission)
register_readonly(BedDay)
register_readonly(BedStatusLog)
register_readonly(Transfer)
register_config(Bed)
register_config(BedType)
register_config(Ward)
