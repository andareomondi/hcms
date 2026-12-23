"""
Fill the catalogues with realistic test data: medicines, laboratory tests, imaging, surgical procedures,
bed types, wards with beds, and theatres. Prices go through billing.apply_price, so every price is
recorded in its history like a price set by hand.

    python manage.py seed_catalogues             # first superuser is the actor
    python manage.py seed_catalogues --user pharmacy@hospital.test

Test data only. It refuses to run unless DJANGO_DEBUG is on, and it does nothing to a record that already
exists (matched by code or name), so running it twice is safe. Medicine names are drug names, and people's
names never appear in this file. Clinical values (reference ranges, critical limits) are placeholders that
clinicians must check before real use.
"""
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from billing import services as billing
from lab.models import TestCatalogue
from pharmacy.models import Medicine
from radiology.models import ImagingProcedure
from staff.models import User
from surgery.models import SurgicalProcedure, Theatre
from wards.models import Bed, BedType, Ward

# code, generic, strength, form, route, unit, price (KES)
MEDICINES = [
    ("PARA500", "Paracetamol", "500 mg", "Tablet", "Oral", "tablet", "5"),
    ("AMOX500", "Amoxicillin", "500 mg", "Capsule", "Oral", "capsule", "12"),
    ("AMOXCLAV625", "Amoxicillin with clavulanic acid", "625 mg", "Tablet", "Oral", "tablet", "45"),
    ("ORS", "Oral rehydration salts", "20.5 g sachet", "Sachet", "Oral", "sachet", "30"),
    ("METF500", "Metformin", "500 mg", "Tablet", "Oral", "tablet", "4"),
    ("AMLO5", "Amlodipine", "5 mg", "Tablet", "Oral", "tablet", "6"),
    ("SALB100", "Salbutamol", "100 mcg", "Inhaler", "Inhalation", "dose", "350"),
    ("ORAL-IRON", "Ferrous sulphate", "200 mg", "Tablet", "Oral", "tablet", "3"),
    ("COARTEM", "Artemether with lumefantrine", "20/120 mg", "Tablet", "Oral", "tablet", "80"),
    ("CEFTRX1G", "Ceftriaxone", "1 g", "Powder for injection", "Intramuscular", "vial", "120"),
    ("DICLO50", "Diclofenac", "50 mg", "Tablet", "Oral", "tablet", "4"),
    ("OMEP20", "Omeprazole", "20 mg", "Capsule", "Oral", "capsule", "9"),
]

# code, name, specimen, unit, ref_low, ref_high, price
TESTS = [
    ("HGB", "Haemoglobin", "Whole blood (EDTA)", "g/dL", "12.0", "17.5", "150"),
    ("WBC", "White blood cell count", "Whole blood (EDTA)", "x10^9/L", "4.0", "11.0", "150"),
    ("PLT", "Platelet count", "Whole blood (EDTA)", "x10^9/L", "150", "450", "150"),
    ("GLU", "Blood glucose, fasting", "Serum", "mmol/L", "3.9", "5.5", "200"),
    ("CREA", "Creatinine", "Serum", "umol/L", "62", "106", "300"),
    ("ALT", "Alanine aminotransferase", "Serum", "U/L", "7", "56", "350"),
    ("MP", "Malaria parasite film", "Whole blood", "", None, None, "250"),
    ("UFULL", "Urine full examination", "Urine", "", None, None, "180"),
    ("HIVRAP", "HIV rapid test", "Whole blood", "", None, None, "0"),
]

# code, name, modality, body part, contrast, price
IMAGING = [
    ("XR-CHEST", "Chest X-ray", "XR", "Chest", False, "1200"),
    ("XR-ABD", "Abdominal X-ray", "XR", "Abdomen", False, "1200"),
    ("US-ABD", "Abdominal ultrasound", "US", "Abdomen", False, "2500"),
    ("US-OBS", "Obstetric ultrasound", "US", "Pelvis", False, "2500"),
    ("CT-HEAD", "CT head", "CT", "Head", False, "14000"),
    ("CT-CHEST-C", "CT chest with contrast", "CT", "Chest", True, "22000"),
    ("MRI-KNEE", "MRI knee", "MRI", "Knee", False, "38000"),
    ("MAMMO", "Mammogram, bilateral", "MAMMO", "Breast", False, "6000"),
]

# code, name, price
PROCEDURES = [
    ("APPY", "Appendicectomy, open", "95000"),
    ("CSEC", "Caesarean section", "120000"),
    ("HERN", "Inguinal hernia repair", "70000"),
    ("CHOLE", "Laparoscopic cholecystectomy", "110000"),
    ("I&D", "Incision and drainage of abscess", "8000"),
    ("CSCLN", "Dilatation and curettage", "25000"),
]

# name, daily price (KES, None = no bed-day price yet)
BED_TYPES = [("General", "2500"), ("Semi-private", "5000"), ("Private", "9000"), ("Isolation", None)]

# code, name, observation interval hours, beds as (label, bed type name, isolation)
WARDS = [
    ("MED", "Medical ward", 4, [("M1", "General", False), ("M2", "General", False), ("M3", "Semi-private", False),
                                ("M4", "Isolation", True)]),
    ("SURG", "Surgical ward", 4, [("S1", "General", False), ("S2", "General", False), ("S3", "Private", False)]),
    ("MAT", "Maternity ward", 2, [("MA1", "General", False), ("MA2", "General", False)]),
]

THEATRES = ["Theatre 1", "Theatre 2", "Minor procedure room"]


def _price(raw):
    return Decimal(raw) if raw not in (None, "") else None


class Command(BaseCommand):
    help = "Fill the medicine, laboratory, imaging, surgery, ward and theatre catalogues with test data."

    def add_arguments(self, parser):
        parser.add_argument("--user", help="Email of the account to record the prices against.")

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("seed_catalogues is for test databases only. Set DJANGO_DEBUG=1 to run it.")
        actor = self._actor(options["user"])
        with transaction.atomic():
            self._medicines(actor)
            self._tests(actor)
            self._imaging(actor)
            self._procedures(actor)
            self._wards(actor)
            for name in THEATRES:
                Theatre.objects.get_or_create(name=name)
        self.stdout.write(self.style.SUCCESS("Catalogues seeded."))

    def _actor(self, email):
        if email:
            user = User.objects.filter(email=email).first()
            if not user:
                raise CommandError(f"No account with email {email}.")
            return user
        user = User.objects.filter(is_superuser=True, is_active=True).first()
        if not user:
            raise CommandError("No superuser found. Create one with create_bootstrap_superuser first.")
        return user

    def _set_price(self, actor, record, raw):
        if raw in (None, ""):
            return
        billing.apply_price(actor, record, raw, reason="Test data")
        record.save()

    def _medicines(self, actor):
        for code, generic, strength, form, route, unit, price in MEDICINES:
            record, created = Medicine.objects.get_or_create(
                code=code, defaults={"generic_name": generic, "strength": strength, "form": form,
                                     "route": route, "unit": unit})
            if created:
                self._set_price(actor, record, price)

    def _tests(self, actor):
        for code, name, specimen, unit, low, high, price in TESTS:
            record, created = TestCatalogue.objects.get_or_create(
                code=code, defaults={"name": name, "specimen": specimen, "unit": unit,
                                     "ref_low": _price(low), "ref_high": _price(high)})
            if created:
                self._set_price(actor, record, price)

    def _imaging(self, actor):
        for code, name, modality, body, contrast, price in IMAGING:
            record, created = ImagingProcedure.objects.get_or_create(
                code=code, defaults={"name": name, "modality": modality, "body_part": body,
                                     "uses_contrast": contrast})
            if created:
                self._set_price(actor, record, price)

    def _procedures(self, actor):
        for code, name, price in PROCEDURES:
            record, created = SurgicalProcedure.objects.get_or_create(code=code, defaults={"name": name})
            if created:
                self._set_price(actor, record, price)

    def _wards(self, actor):
        types = {}
        for name, price in BED_TYPES:
            bed_type, created = BedType.objects.get_or_create(name=name)
            if created:
                self._set_price(actor, bed_type, price)
            types[name] = bed_type
        for code, name, hours, beds in WARDS:
            ward, _ = Ward.objects.get_or_create(code=code, defaults={"name": name,
                                                                      "observation_interval_hours": hours})
            for label, type_name, isolation in beds:
                Bed.objects.get_or_create(ward=ward, label=label,
                                          defaults={"bed_type": types[type_name], "isolation": isolation})
