"""
Moves prices from the shared price list onto the records that use them.

- Each record with a price item gets that item's amount in its own `price` field.
- Every PriceRevision becomes a history row on the record (simple-history table), so the
  change log survives with its amount, time, user and reason.
- Each CONSULT_<type> price item becomes a ConsultationFee with its own history.
- Charges keep a copy of the code of the item they were billed under (`item_code`).

Nothing is deleted here. The old price item and revision tables are removed in a later migration.
"""
from django.db import migrations
from django.utils import timezone

HOSTS = [
    ("pharmacy", "Medicine", "HistoricalMedicine"),
    ("lab", "TestCatalogue", "HistoricalTestCatalogue"),
    ("lab", "LabPanel", "HistoricalLabPanel"),
    ("radiology", "ImagingProcedure", "HistoricalImagingProcedure"),
    ("surgery", "SurgicalProcedure", "HistoricalSurgicalProcedure"),
    ("wards", "BedType", "HistoricalBedType"),
    ("maternity", "DeliveryPrice", "HistoricalDeliveryPrice"),
]


def _history_rows(apps, historical_model, record, revisions, fallback_amount):
    """One history row per revision, each carrying the record's fields at the time (current values)."""
    field_names = {f.attname for f in historical_model._meta.concrete_fields}
    base = {f.attname: getattr(record, f.attname) for f in record._meta.concrete_fields
            if f.attname in field_names}
    if not revisions:
        historical_model.objects.create(**{**base, "price": fallback_amount, "history_date": timezone.now(),
                                           "history_type": "+", "history_change_reason": "Migrated from price list"})
        return
    for rev in revisions:
        historical_model.objects.create(**{**base, "price": rev.amount, "history_date": rev.changed_at,
                                           "history_type": "+", "history_user_id": rev.changed_by_id,
                                           "history_change_reason": rev.reason[:100]})


def forwards(apps, schema_editor):
    PriceItem = apps.get_model("billing", "PriceItem")
    PriceRevision = apps.get_model("billing", "PriceRevision")
    Charge = apps.get_model("billing", "Charge")
    ConsultationFee = apps.get_model("billing", "ConsultationFee")
    HistoricalConsultationFee = apps.get_model("billing", "HistoricalConsultationFee")

    for app_label, model_name, historical_name in HOSTS:
        Model = apps.get_model(app_label, model_name)
        Historical = apps.get_model(app_label, historical_name)
        for record in Model.objects.filter(price_item__isnull=False).select_related("price_item"):
            item = record.price_item
            revisions = list(PriceRevision.objects.filter(item_id=item.pk).order_by("changed_at"))
            _history_rows(apps, Historical, record, revisions, item.amount)
            record.price = item.amount
            record.save(update_fields=["price"])

    for item in PriceItem.objects.filter(code__startswith="CONSULT_"):
        encounter_type = item.code[len("CONSULT_"):]
        fee = ConsultationFee.objects.create(encounter_type=encounter_type, price=item.amount, active=item.active)
        revisions = list(PriceRevision.objects.filter(item_id=item.pk).order_by("changed_at"))
        _history_rows(apps, HistoricalConsultationFee, fee, revisions, item.amount)

    for charge in Charge.objects.filter(price_item__isnull=False).select_related("price_item"):
        charge.item_code = charge.price_item.code[:40]
        charge.save(update_fields=["item_code"])


class Migration(migrations.Migration):

    dependencies = [
        ("billing", "0005_record_prices_add"),
        ("pharmacy", "0004_record_prices_add"),
        ("lab", "0004_record_prices_add"),
        ("radiology", "0004_record_prices_add"),
        ("surgery", "0004_record_prices_add"),
        ("wards", "0005_record_prices_add"),
        ("maternity", "0004_record_prices_add"),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
