"""Pharmacy dashboard builders. Same contract as dashboards.charts (scope None = whole system)."""
from collections import Counter

from triage.charts import _bar, _doughnut, _per_day

from .models import Dispense, Medicine, Prescription, SerialUnit, StockAdjustment, StockBatch, StockMovement
from .services import expiry_state
from .services import on_hand as ph_on_hand


def medicines_by_form(scope=None):
    counts = Counter(m.form or "Not set" for m in Medicine.objects.filter(active=True))
    keys = sorted(counts)
    return _doughnut(keys, [counts[k] for k in keys], "Active medicines by form")


def prescriptions_by_status(scope=None):
    labels = dict(Prescription.STATUS)
    counts = Counter(Prescription.objects.values_list("status", flat=True))
    keys = list(labels)
    return _bar([labels[k] for k in keys], [counts.get(k, 0) for k in keys], "Prescriptions by status")


def dispensed_per_day(scope=None):
    labels, values = _per_day(Dispense.objects.all(), "dispensed_at")
    return _bar(labels, values, "Dispensings per day")


def stock_expiry_status(scope=None):
    counts = Counter(expiry_state(b) for b in StockBatch.objects.all() if _has_stock(b))
    keys = [("OK", "Within date"), ("EXPIRING", "Expiring in 90 days"), ("EXPIRED", "Expired")]
    return _bar([label for _, label in keys], [counts.get(k, 0) for k, _ in keys],
                "Batches with stock, by expiry")


def _has_stock(batch):
    return batch.movements.exists() and sum(m.quantity for m in batch.movements.all()) > 0


def stock_movements_by_kind(scope=None):
    labels = dict(StockMovement.KIND)
    counts = Counter(StockMovement.objects.values_list("kind", flat=True))
    keys = list(labels)
    return _doughnut([labels[k] for k in keys], [counts.get(k, 0) for k in keys], "Stock movements by kind")


def stock_value_by_medicine(scope=None):
    totals = {}
    for batch in StockBatch.objects.select_related("medicine"):
        price = batch.medicine.price or 0
        totals[str(batch.medicine)] = totals.get(str(batch.medicine), 0) + ph_on_hand(batch) * float(price)
    labels = sorted(totals)
    return _bar(labels, [("Stock value", [round(totals[k], 2) for k in labels])], "Stock value by medicine")


def stock_adjustments_by_status(scope=None):
    counts = Counter(StockAdjustment.objects.values_list("status", flat=True))
    labels = [dict(StockAdjustment.STATUS).get(k, k) for k in counts]
    return _bar(labels, [("Adjustments", list(counts.values()))], "Stock adjustments by status")


def serials_by_status(scope=None):
    labels = dict(SerialUnit.STATUS)
    counts = Counter(SerialUnit.objects.values_list("status", flat=True))
    keys = list(labels)
    return _doughnut([labels[k] for k in keys], [counts.get(k, 0) for k in keys], "Packs by status")


BUILDERS = {
    "serials_by_status": serials_by_status,
    "stock_value_by_medicine": stock_value_by_medicine,
    "stock_adjustments_by_status": stock_adjustments_by_status,
    "medicines_by_form": medicines_by_form,
    "prescriptions_by_status": prescriptions_by_status,
    "dispensed_per_day": dispensed_per_day,
    "stock_expiry_status": stock_expiry_status,
    "stock_movements_by_kind": stock_movements_by_kind,
}
