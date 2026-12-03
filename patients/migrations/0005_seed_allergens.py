from django.db import migrations

# Starter catalogue. Staff can change it in admin. Existing rows are never overwritten.
SEED = {
    "Penicillins": ("DRUG", ["Penicillin", "Amoxicillin", "Ampicillin", "Cloxacillin"]),
    "Cephalosporins": ("DRUG", ["Cefalexin", "Ceftriaxone", "Cefuroxime"]),
    "Sulfonamides": ("DRUG", ["Co-trimoxazole", "Sulfadoxine-pyrimethamine"]),
    "NSAIDs and aspirin": ("DRUG", ["Aspirin", "Ibuprofen", "Diclofenac"]),
    "Local anaesthetics": ("DRUG", ["Lidocaine", "Bupivacaine"]),
    "Iodinated contrast": ("OTHER", ["Iodine contrast media", "Iodine"]),
    "Nuts and seeds": ("FOOD", ["Peanuts", "Tree nuts", "Sesame"]),
    "Dairy and eggs": ("FOOD", ["Cow's milk", "Eggs"]),
    "Seafood": ("FOOD", ["Shellfish", "Fish"]),
    "Cereals": ("FOOD", ["Wheat", "Soy"]),
    "Latex": ("ENVIRONMENT", ["Latex"]),
    "Inhaled allergens": ("ENVIRONMENT", ["Dust mites", "Pollen", "Pet dander", "Mould"]),
    "Insect stings": ("ENVIRONMENT", ["Bee venom", "Wasp venom"]),
}


def seed(apps, schema_editor):
    AllergenClass = apps.get_model("patients", "AllergenClass")
    Allergen = apps.get_model("patients", "Allergen")
    for class_name, (category, names) in SEED.items():
        cls, _ = AllergenClass.objects.get_or_create(name=class_name)
        for name in names:
            Allergen.objects.get_or_create(allergen_class=cls, name=name, defaults={"category": category})


class Migration(migrations.Migration):
    dependencies = [("patients", "0004_allergen_catalogue")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
