"""
Clean reference data for a new hospital: departments, one example site, the standard laboratory test and
imaging catalogues, the standard medicines (with no stock), and the employee ID counter. Safe to run more than once: existing items are kept, and only an empty price is filled in.

Every catalogue item gets a default price of KES 500 (set through billing.apply_price, so it has a price
history). Reference ranges are NOT seeded: they are clinical values that clinicians must enter and sign off.
"""
from decimal import Decimal

from django.core.management.base import BaseCommand

from billing import services as billing
from clocking.models import Location, Site
from lab.models import TestCatalogue
from pharmacy.models import Medicine
from radiology.models import ImagingProcedure
from rules import DeptKind, LocKind, suggested_capacity
from staff.models import Department, EmployeeIdCounter, User

DEFAULT_PRICE = Decimal("500.00")

# code, name, specimen, unit, result type
LAB_TESTS = [
    ("FBC", "Full blood count", "Whole blood (EDTA)", "", "NUMERIC"),
    ("HB", "Haemoglobin", "Whole blood (EDTA)", "g/dL", "NUMERIC"),
    ("ESR", "Erythrocyte sedimentation rate", "Whole blood (EDTA)", "mm/h", "NUMERIC"),
    ("BLOODGRP", "Blood group and Rh", "Whole blood (EDTA)", "", "TEXT"),
    ("XMATCH", "Cross-match", "Whole blood (EDTA)", "", "TEXT"),
    ("PT-INR", "Prothrombin time (INR)", "Plasma (citrate)", "", "NUMERIC"),
    ("GLU", "Blood glucose (random)", "Plasma (fluoride)", "mmol/L", "NUMERIC"),
    ("HBA1C", "Glycated haemoglobin (HbA1c)", "Whole blood (EDTA)", "%", "NUMERIC"),
    ("UE", "Urea and electrolytes", "Serum", "", "NUMERIC"),
    ("CREA", "Creatinine", "Serum", "umol/L", "NUMERIC"),
    ("LFT", "Liver function tests", "Serum", "", "NUMERIC"),
    ("ALT", "Alanine aminotransferase (ALT)", "Serum", "U/L", "NUMERIC"),
    ("AST", "Aspartate aminotransferase (AST)", "Serum", "U/L", "NUMERIC"),
    ("ALP", "Alkaline phosphatase", "Serum", "U/L", "NUMERIC"),
    ("BILI", "Total bilirubin", "Serum", "umol/L", "NUMERIC"),
    ("ALB", "Albumin", "Serum", "g/L", "NUMERIC"),
    ("LIPID", "Lipid profile", "Serum", "", "NUMERIC"),
    ("TSH", "Thyroid stimulating hormone", "Serum", "mIU/L", "NUMERIC"),
    ("CRP", "C-reactive protein", "Serum", "mg/L", "NUMERIC"),
    ("HIV", "HIV rapid test", "Whole blood", "", "POSITIVE_NEGATIVE"),
    ("HBSAG", "Hepatitis B surface antigen", "Serum", "", "POSITIVE_NEGATIVE"),
    ("VDRL", "Syphilis screen (VDRL/RPR)", "Serum", "", "POSITIVE_NEGATIVE"),
    ("MALRDT", "Malaria rapid diagnostic test", "Whole blood", "", "POSITIVE_NEGATIVE"),
    ("HCG", "Pregnancy test (urine)", "Urine", "", "POSITIVE_NEGATIVE"),
    ("UA", "Urinalysis", "Urine", "", "TEXT"),
    ("UCS", "Urine culture and sensitivity", "Urine", "", "TEXT"),
    ("BCS", "Blood culture", "Whole blood", "", "TEXT"),
    ("STOOLM", "Stool microscopy", "Stool", "", "TEXT"),
    ("TBXPERT", "TB molecular test (Xpert)", "Sputum", "", "TEXT"),
]

# code, name, modality, body part, uses contrast
IMAGING = [
    ("XR-CHEST", "Chest X-ray", "XR", "Chest", False),
    ("XR-ABD", "Abdominal X-ray", "XR", "Abdomen", False),
    ("XR-LSPINE", "Lumbar spine X-ray", "XR", "Spine", False),
    ("XR-LIMB", "Limb X-ray", "XR", "Limb", False),
    ("US-ABD", "Abdominal ultrasound", "US", "Abdomen", False),
    ("US-PELV", "Pelvic ultrasound", "US", "Pelvis", False),
    ("US-OBS", "Obstetric ultrasound", "US", "Pelvis", False),
    ("US-THY", "Thyroid ultrasound", "US", "Neck", False),
    ("CT-HEAD", "CT head", "CT", "Head", False),
    ("CT-CHEST", "CT chest", "CT", "Chest", False),
    ("CT-ABDPELV", "CT abdomen and pelvis", "CT", "Abdomen", True),
    ("MRI-BRAIN", "MRI brain", "MRI", "Head", False),
    ("MAMMO", "Mammogram", "MAMMO", "Breast", False),
]

# Medicines start with NO stock: no batch is created, so nothing can be dispensed until stock is received.
# code, generic name, strength, form, route, unit, price (KES). Prices are set once, through billing.apply_price.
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

DEPARTMENTS = [
    ("Outpatient Clinic", "CLINIC", DeptKind.CLINICAL),
    ("Reception and Registry", "REG", DeptKind.ADMIN),
    ("Emergency", "EMRG", DeptKind.CLINICAL),
    ("Laboratory", "LAB", DeptKind.DIAGNOSTIC),
    ("Radiology", "RAD", DeptKind.DIAGNOSTIC),
    ("Pharmacy", "PHARM", DeptKind.PHARMACY),
    ("Billing", "BILL", DeptKind.BILLING),
    ("General Ward", "WARD", DeptKind.WARD),
]


class Command(BaseCommand):
    help = "Seed departments, one example site, the standard lab and imaging catalogues, and the ID counter."

    def _price_actor(self):
        return User.objects.filter(is_superuser=True, is_active=True).first()

    def _default_price(self, actor, record):
        """Fills an empty price only. A price already set, by anyone, is never changed here."""
        if actor is not None and record.price is None:
            billing.apply_price(actor, record, str(DEFAULT_PRICE), reason="Default catalogue price")
            record.save()

    def _medicines(self, stdout):
        actor = self._price_actor()
        created = 0
        for code, generic, strength, form, route, unit, price in MEDICINES:
            record, is_new = Medicine.objects.get_or_create(
                code=code, defaults={"generic_name": generic, "strength": strength, "form": form,
                                     "route": route, "unit": unit})
            created += int(is_new)
            if actor is not None and record.price is None:
                billing.apply_price(actor, record, price, reason="Default catalogue price")
                record.save()
        stdout.write(f"Medicines added: {created} of {len(MEDICINES)} (no stock received).")

    def _catalogues(self, stdout):
        actor = self._price_actor()
        if actor is None:
            stdout.write(self.style.WARNING(
                "No superuser yet: catalogue items were created without a price. Create the first "
                "superuser and run this command again to set the KES 500 default."))
        created_tests = created_imaging = 0
        for code, name, specimen, unit, result_type in LAB_TESTS:
            record, created = TestCatalogue.objects.get_or_create(
                code=code, defaults={"name": name, "specimen": specimen, "unit": unit, "result_type": result_type})
            created_tests += int(created)
            self._default_price(actor, record)
        for code, name, modality, body, contrast in IMAGING:
            record, created = ImagingProcedure.objects.get_or_create(
                code=code, defaults={"name": name, "modality": modality, "body_part": body,
                                     "uses_contrast": contrast})
            created_imaging += int(created)
            self._default_price(actor, record)
        stdout.write(f"Laboratory tests added: {created_tests} of {len(LAB_TESTS)}. "
                     f"Imaging procedures added: {created_imaging} of {len(IMAGING)}.")

    def handle(self, *args, **options):
        for name, code, kind in DEPARTMENTS:
            Department.objects.update_or_create(code=code, defaults={"name": name, "kind": kind})
        EmployeeIdCounter.objects.get_or_create(key="global")

        site, _ = Site.objects.get_or_create(code="MAIN", defaults={"name": "Main Hospital"})
        reg = Department.objects.get(code="REG")
        clinic = Department.objects.get(code="CLINIC")
        lab = Department.objects.get(code="LAB")

        examples = [
            (reg, LocKind.DESK, "REG-D1", "Registration Desk 1", 1),
            (reg, LocKind.DESK, "REG-D2", "Registration Desk 2", 1),
            (reg, LocKind.DESK, "REG-D3", "Registration Desk 3", 1),
            (clinic, LocKind.ROOM, "CLIN-3", "Consulting Room 3", 1),
            (clinic, LocKind.WAITING_AREA, "CLIN-WAIT", "Clinic Waiting Area", 6),
            (lab, LocKind.LAB_BENCH, "LAB-B1", "Lab Bench 1", 1),
            (lab, LocKind.SAMPLE_STORE, "LAB-STORE", "Sample Store", 2),
        ]
        for dept, kind, code, name, cap in examples:
            Location.objects.update_or_create(
                site=site, code=code,
                defaults={"department": dept, "kind": kind, "name": name,
                          "capacity": cap or suggested_capacity(kind)},
            )
        self._catalogues(self.stdout)
        self._medicines(self.stdout)
        self.stdout.write(self.style.SUCCESS("Reference data seeded."))
