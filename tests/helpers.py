"""Shared test setup. Builds staff through the real services, not by bypassing them."""
from datetime import date, timedelta

from django.utils import timezone

# A reason for admission that meets the 100-character rule.
LONG_ADMISSION_REASON = (
    "Community-acquired pneumonia with fever, productive cough and hypoxia; needs oxygen and IV antibiotics."
)

from clocking.models import Location, Site
from rules import DeptKind, LocKind
from staff.models import Department, EmployeeIdCounter, RoleAssignment, StaffMember, User
from staff.services import next_employee_id


def department(code="CLINIC", kind=DeptKind.CLINICAL, name=None):
    dept, _ = Department.objects.get_or_create(code=code, defaults={"name": name or code.title(), "kind": kind})
    return dept


def staff_member(email, role, dept=None, extra_depts=(), starts_on=None, ends_on=None, password="pass-12345-ok"):
    dept = dept or department()
    user = User.objects.create_user(email=email, password=password, first_name="Test", last_name=email.split("@")[0])
    staff = StaffMember.objects.create(user=user, employee_id=next_employee_id(role), primary_department=dept)
    staff.departments.set([dept, *extra_depts])
    RoleAssignment.objects.create(staff=staff, role=role, starts_on=starts_on or date.today() - timedelta(days=1),
                                  ends_on=ends_on)
    return staff


def superuser(email="root@hospital.local", password="pass-12345-ok"):
    return User.objects.create_superuser(email=email, password=password, first_name="Root", last_name="User")


def location(code, dept, capacity=1, kind=LocKind.DESK, site=None):
    site = site or Site.objects.get_or_create(code="MAIN", defaults={"name": "Main"})[0]
    return Location.objects.create(site=site, department=dept, kind=kind, name=f"Loc {code}",
                                   code=code, capacity=capacity)


def ensure_counter():
    EmployeeIdCounter.objects.get_or_create(key="global")


def now():
    return timezone.now()


def priced_delivery(admin, reception, patient):
    """Sets a price for every delivery type and opens a visit for the mother. Returns the visit."""
    from decimal import Decimal

    from maternity import services as mat
    from maternity.models import Delivery
    from triage import services as triage

    for code, _label in Delivery.TYPE:
        item = Decimal("15000.00")
        mat.save_delivery_price(admin, {"delivery_type": code, "price": str(item)})
    return triage.open_encounter(reception, patient, encounter_type="EMERGENCY", chief_complaint="Labour")


def settle(officer, encounter):
    """Billing posts every provisional charge, then the visit is paid in full. The order real visits follow:
    a charge is posted before it is paid, and a sample or scan waits until both have happened."""
    from billing import services as b

    if b.awaiting_approval(encounter):
        b.approve_charges(officer, encounter)
    if b.balance(encounter) > 0:
        b.record_payment(officer, encounter, amount=str(b.balance(encounter)), method="CASH")


def second_verifier():
    """Turns on the Settings flags that require a second person to verify lab results and radiology reports.
    They are off by default, so tests about the two-person rule switch them on for their class."""
    from unittest import mock

    import rules.rules as rules_module
    return mock.patch.dict(rules_module.VERIFICATION, {"lab_second_verifier": True,
                                                       "radiology_second_verifier": True})

