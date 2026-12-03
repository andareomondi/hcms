"""Admin registrations. Clinical and audit records are read-only; catalogues are editable."""
from hospital_system.admin_helpers import register_config, register_readonly
from .models import ImagingOrder, ImagingProcedure, ImagingReport, ImagingStudy

register_readonly(ImagingOrder)
register_readonly(ImagingReport)
register_config(ImagingProcedure)
register_readonly(ImagingStudy)
