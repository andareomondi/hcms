"""Admin registrations. Clinical and audit records are read-only; catalogues are editable."""
from hospital_system.admin_helpers import register_config, register_readonly
from .models import LabOrder, LabPanel, LabReferenceRange, LabResult, TestCatalogue

register_readonly(LabOrder)
register_readonly(LabResult)
register_config(TestCatalogue)
register_config(LabReferenceRange)
register_config(LabPanel)
