"""Admin registrations. Clinical and audit records are read-only; catalogues are editable."""
from hospital_system.admin_helpers import register_config, register_readonly
from .models import (AnaestheticEvent, RecoveryObservation, SurgicalCase, SurgicalComplication, SurgicalConsent,
                     SurgicalProcedure, SurgicalSignOff, SurgicalTeamMember, Theatre, TheatreRecord,
                     TheatreStockBatch, TheatreStockItem, TheatreStockMovement)

for model in (SurgicalCase, TheatreRecord, SurgicalConsent, SurgicalTeamMember, AnaestheticEvent,
              RecoveryObservation, SurgicalComplication, SurgicalSignOff, TheatreStockBatch, TheatreStockMovement):
    register_readonly(model)
register_config(SurgicalProcedure)
register_config(Theatre)
register_config(TheatreStockItem)
