from django.db import migrations, models


class Migration(migrations.Migration):
    """Payer details on payments. Added as its own step so databases already on 0001-0002 can upgrade."""

    dependencies = [
        ("billing", "0002_seed_prices"),
    ]

    operations = [
        migrations.AddField(
            model_name="payment",
            name="payer_type",
            field=models.CharField(choices=[("SELF", "The patient"), ("OTHER", "Another adult")],
                                   default="SELF", max_length=10),
        ),
        migrations.AddField(
            model_name="payment",
            name="payer_relationship",
            field=models.CharField(blank=True, max_length=60),
        ),
        migrations.AddField(
            model_name="payment",
            name="payer_id_number",
            field=models.CharField(blank=True, max_length=40),
        ),
        migrations.AddField(
            model_name="payment",
            name="payer_phone",
            field=models.CharField(blank=True, max_length=20),
        ),
    ]
