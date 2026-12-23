"""Admin registrations. Clinical and audit records are read-only; catalogues are editable."""
from hospital_system.admin_helpers import register_config, register_readonly
from .models import (BillingAccount, Charge, ConsultationFee, Discount, Payment, PaymentAllocation,
                     ReceiptCounter, Refund, RefundRequest)

for model in (Charge, Payment, Refund, ReceiptCounter, BillingAccount, PaymentAllocation,
              Discount, RefundRequest):
    register_readonly(model)
register_config(ConsultationFee)
