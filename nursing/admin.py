"""Admin registrations. Clinical and audit records are read-only; catalogues are editable."""
from hospital_system.admin_helpers import register_config, register_readonly
from .models import Administration, Observation

register_readonly(Administration)
register_readonly(Observation)
