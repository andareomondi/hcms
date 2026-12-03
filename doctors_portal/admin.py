"""Admin registrations. Clinical and audit records are read-only; catalogues are editable."""
from hospital_system.admin_helpers import register_config, register_readonly
from .models import ClinicalNote, ClinicalNoteAddendum, NoteTemplate, Referral

register_readonly(ClinicalNote)
register_readonly(ClinicalNoteAddendum)
register_config(NoteTemplate)
register_readonly(Referral)
