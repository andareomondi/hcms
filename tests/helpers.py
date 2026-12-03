"""Shared test setup. Builds staff through the real services, not by bypassing them."""
from datetime import date, timedelta

from django.utils import timezone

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

    from billing.models import PriceItem
    from maternity import services as mat
    from maternity.models import Delivery
    from triage import services as triage

    for code, _label in Delivery.TYPE:
        item = PriceItem.objects.create(code=f"DEL_{code}", name=f"Delivery {code}", amount=Decimal("15000.00"))
        mat.save_delivery_price(admin, {"delivery_type": code, "price_item": str(item.pk)})
    return triage.open_encounter(reception, patient, encounter_type="EMERGENCY", chief_complaint="Labour")
