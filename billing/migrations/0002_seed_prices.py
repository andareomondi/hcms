"""
Starting price list. Every amount here is a PLACEHOLDER until the hospital sets its tariff on the Prices page.
Changing a price later adds a history row (PriceRevision); this migration only seeds the first one.
"""
from decimal import Decimal

from django.db import migrations

STARTING_PRICES = [
    ("CONSULT_ROUTINE", "Routine consultation", Decimal("1000.00")),
    ("CONSULT_PREGNANCY_CHECKUP", "Pregnancy checkup consultation", Decimal("1000.00")),
    ("CONSULT_EMERGENCY", "Emergency consultation", Decimal("1500.00")),
    ("CONSULT_RESUSCITATION", "Resuscitation consultation", Decimal("2000.00")),
]


def seed(apps, schema_editor):
    PriceItem = apps.get_model("billing", "PriceItem")
    PriceRevision = apps.get_model("billing", "PriceRevision")
    User = apps.get_model("staff", "User")
    # No author is required: a fresh install has no superuser yet, and every visit needs a price.
    first_admin = User.objects.filter(is_superuser=True).order_by("pk").first()
    for code, name, amount in STARTING_PRICES:
        if PriceItem.objects.filter(code=code).exists():
            continue
        item = PriceItem.objects.create(code=code, name=name, amount=amount)
        PriceRevision.objects.create(item=item, amount=amount, reason="Starting placeholder tariff",
                                     changed_by=first_admin)


class Migration(migrations.Migration):
    dependencies = [
        ("billing", "0001_initial"),
        ("staff", "0001_initial"),
    ]

    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
