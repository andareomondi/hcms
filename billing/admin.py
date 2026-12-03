"""Admin registrations. Clinical and audit records are read-only; catalogues are editable."""
from hospital_system.admin_helpers import register_config, register_readonly
from .models import (BillingAccount, Charge, Discount, Payment, PaymentAllocation, PriceItem, PriceRevision,
                     ReceiptCounter, Refund, RefundRequest)

for model in (Charge, Payment, Refund, ReceiptCounter, PriceRevision, BillingAccount, PaymentAllocation,
              Discount, RefundRequest):
    register_readonly(model)
register_config(PriceItem)
