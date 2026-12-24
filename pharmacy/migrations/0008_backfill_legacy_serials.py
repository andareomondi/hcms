"""
Stock received before serial tracking has no pack serials, so it could not be dispensed once draws read
serials. Each batch that still holds stock gets one placeholder serial for its current on-hand, so the
stock stays dispensable. Placeholder serials are named LEGACY-... and can be told apart in the serial list.
Reversing leaves the placeholder rows in place: stock is never deleted.
"""
from django.db import migrations
from django.db.models import Sum


def backfill(apps, schema_editor):
    StockBatch = apps.get_model("pharmacy", "StockBatch")
    SerialUnit = apps.get_model("pharmacy", "SerialUnit")
    for batch in StockBatch.objects.all():
        on_hand = batch.movements.aggregate(total=Sum("quantity"))["total"] or 0
        if on_hand <= 0 or SerialUnit.objects.filter(batch=batch).exists():
            continue
        SerialUnit.objects.create(serial=f"LEGACY-{batch.pk.hex[:16]}", medicine_id=batch.medicine_id,
                                  batch=batch, doses_total=on_hand, doses_remaining=on_hand,
                                  status="IN_STOCK")


class Migration(migrations.Migration):

    dependencies = [
        ("pharmacy", "0007_serial_units"),
    ]

    operations = [
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
