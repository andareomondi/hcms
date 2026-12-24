"""Admin registrations. Clinical and audit records are read-only; catalogues are editable."""
from hospital_system.admin_helpers import register_config, register_readonly
from .models import Dispense, Medicine, Prescription, StockAdjustment, SerialUnit, StockBatch, StockMovement, StockUnit

register_readonly(Dispense)
register_readonly(Prescription)
register_readonly(StockBatch)
register_readonly(StockMovement)
register_readonly(SerialUnit)
register_config(Medicine)
register_readonly(StockAdjustment)
register_config(StockUnit)
