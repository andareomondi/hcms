"""Clean reference data: departments and an example site. Safe to run more than once."""
from django.core.management.base import BaseCommand

from clocking.models import Location, Site
from rules import DeptKind, LocKind, suggested_capacity
from staff.models import Department, EmployeeIdCounter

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
    help = "Seed departments, one example site, and the employee ID counter."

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
        self.stdout.write(self.style.SUCCESS("Reference data seeded."))
