"""Admin registrations. Clinical and audit records are read-only; catalogues are editable."""
from hospital_system.admin_helpers import register_config, register_readonly
from .models import Encounter, QueueEntry, TriageVitals

register_readonly(Encounter)
register_readonly(QueueEntry)
register_readonly(TriageVitals)
