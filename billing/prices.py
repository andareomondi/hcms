"""
Where prices live. Each priced record (medicine, lab test, lab panel, imaging procedure, surgical procedure,
bed type, delivery price) holds its own `price`. Consultation fees are one row per encounter type.
simple-history keeps every change to those rows, with who and why.

This module only reads and routes. Changing a price goes through billing.services.set_price.
"""
from django.apps import apps

# key: (app label, model name, history model name, label shown on the Prices page)
PRICED = [
    ("consult", "billing", "ConsultationFee", "HistoricalConsultationFee", "Consultation fee"),
    ("medicine", "pharmacy", "Medicine", "HistoricalMedicine", "Medicine"),
    ("lab_test", "lab", "TestCatalogue", "HistoricalTestCatalogue", "Laboratory test"),
    ("lab_panel", "lab", "LabPanel", "HistoricalLabPanel", "Laboratory panel"),
    ("imaging", "radiology", "ImagingProcedure", "HistoricalImagingProcedure", "Imaging procedure"),
    ("surgery", "surgery", "SurgicalProcedure", "HistoricalSurgicalProcedure", "Surgical procedure"),
    ("bed_type", "wards", "BedType", "HistoricalBedType", "Bed type"),
    ("delivery", "maternity", "DeliveryPrice", "HistoricalDeliveryPrice", "Delivery"),
]
_BY_KEY = {key: (app, model, label) for key, app, model, _hist, label in PRICED}


def model_for(key):
    if key not in _BY_KEY:
        raise KeyError(key)
    app, model, _label = _BY_KEY[key]
    return apps.get_model(app, model)


def record_for(key, pk):
    return model_for(key).objects.filter(pk=pk).first()


def priced_rows():
    """Every priced record in one list, for the Prices page and the admin hub. Unpriced records are included
    with price None so billing can see what still needs a price."""
    rows = []
    for key, app, model_name, _hist, label in PRICED:
        model = apps.get_model(app, model_name)
        for obj in model.objects.all().order_by("pk"):
            rows.append({"key": key, "label": label, "pk": obj.pk, "name": str(obj),
                         "price": obj.price, "active": getattr(obj, "active", True)})
    return rows


def history_models():
    return [apps.get_model(app, hist) for _key, app, _model, hist, _label in PRICED]
