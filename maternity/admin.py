"""Admin registrations. Clinical and audit records are read-only; catalogues are editable."""
from hospital_system.admin_helpers import register_config, register_readonly
from .models import (ANCVisit, Delivery, DeliveryPrice, LabourBed, LabourStay, NameCorrection, Newborn, Pregnancy,
                     Vaccination)

for model in (ANCVisit, Delivery, Newborn, Pregnancy, LabourStay, NameCorrection, Vaccination):
    register_readonly(model)
register_config(LabourBed)
register_config(DeliveryPrice)
