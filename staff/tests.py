from datetime import date, timedelta
from unittest import mock

from django.contrib.auth.hashers import check_password
from django.core.exceptions import PermissionDenied
from django.core.exceptions import ValidationError
from django.core import mail
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

import rules
from rules import DeptKind, Role
from staff.models import Department, EmployeeIdCounter, RegistrationRequest, RoleAssignment, StaffMember, User
from staff.permissions import has_capability
from staff.services import (approve_request, decline_request, deactivate_staff, grant_role,
                            next_employee_id, post_login_destination, submit_registration,
                            validate_role_placement)
from tests.helpers import department, ensure_counter, staff_member, superuser

OPEN = {"open": True, "opened_at": timezone.now().isoformat(), "auto_close_hours": 72}


class EmployeeIdTests(TestCase):
    def setUp(self):
        ensure_counter()

    def test_format_uses_role_code_and_zero_padded_number(self):
        self.assertEqual(next_employee_id(Role.DOCTOR), "EMP-DOC-0001")
        self.assertEqual(next_employee_id(Role.NURSE), "EMP-NUR-0002")

    def test_one_counter_for_everyone(self):
        next_employee_id(Role.DOCTOR)
        self.assertEqual(EmployeeIdCounter.objects.get(key="global").value, 1)


class PlacementTests(TestCase):
    def test_reception_cannot_be_placed_in_a_diagnostic_department(self):
        lab = department("LAB", DeptKind.DIAGNOSTIC, "Laboratory")
        with self.assertRaises(ValidationError):
            validate_role_placement(Role.RECEPTION, lab)

    def test_doctor_can_be_placed_in_a_clinical_department(self):
        validate_role_placement(Role.DOCTOR, department("CLINIC", DeptKind.CLINICAL))


class RegistrationTests(TestCase):
    def setUp(self):
        ensure_counter()

    def test_registration_is_closed_by_default(self):
        self.assertFalse(rules.registration_open())
        response = Client().get(reverse("staff:register"))
        self.assertContains(response, "Registration is Closed")

    def test_registration_closes_after_the_auto_close_period(self):
        past = timezone.now() - timedelta(hours=73)
        with mock.patch.dict(rules.rules.REGISTRATION, {"open": True, "opened_at": past.isoformat()}):
            self.assertFalse(rules.registration_open())

    def test_open_registration_creates_a_pending_request_with_hashed_password(self):
        with mock.patch.dict(rules.rules.REGISTRATION, OPEN):
            req = submit_registration(email="New.Person@Hospital.local", first_name="New", last_name="Person",
                                      password="correct-horse-9")
        self.assertEqual(req.email, "new.person@hospital.local")
        self.assertNotEqual(req.password_hash, "correct-horse-9")
        self.assertTrue(check_password("correct-horse-9", req.password_hash))
        self.assertFalse(User.objects.filter(email=req.email).exists())

    def test_same_response_for_existing_email(self):
        staff_member("taken@hospital.local", Role.DOCTOR)
        with mock.patch.dict(rules.rules.REGISTRATION, OPEN):
            self.assertIsNone(submit_registration(email="taken@hospital.local", first_name="A", last_name="B",
                                                  password="correct-horse-9"))


class ApprovalTests(TestCase):
    def setUp(self):
        ensure_counter()
        self.admin = staff_member("admin@hospital.local", Role.ADMIN)
        self.dept = department("CLINIC", DeptKind.CLINICAL)
        with mock.patch.dict(rules.rules.REGISTRATION, OPEN):
            self.req = submit_registration(email="dr@hospital.local", first_name="Dana", last_name="Doc",
                                           password="correct-horse-9")

    def test_approval_creates_user_staff_record_and_roles(self):
        staff = approve_request(self.req, approver=self.admin.user, roles=[Role.DOCTOR, Role.NURSE],
                                primary_department=self.dept)
        self.assertTrue(staff.user.is_active)
        self.assertRegex(staff.employee_id, r"^EMP-DOC-\d{4}$")
        self.assertEqual(staff.employee_id, "EMP-DOC-0002")  # 0001 was issued to the admin in setUp
        self.assertEqual(RoleAssignment.objects.filter(staff=staff, revoked_at__isnull=True).count(), 2)
        self.req.refresh_from_db()
        self.assertEqual(self.req.status, "APPROVED")
        self.assertEqual(self.req.password_hash, "")
        self.assertTrue(check_password("correct-horse-9", staff.user.password))

    def test_approval_refuses_an_invalid_placement(self):
        lab = department("LAB", DeptKind.DIAGNOSTIC, "Laboratory")
        with self.assertRaises(ValidationError):
            approve_request(self.req, approver=self.admin.user, roles=[Role.RECEPTION], primary_department=lab)
        self.req.refresh_from_db()
        self.assertEqual(self.req.status, "PENDING")

    def test_only_superuser_can_create_admin_accounts(self):
        with self.assertRaises(PermissionDenied):
            approve_request(self.req, approver=self.admin.user, roles=[Role.ADMIN], primary_department=self.dept)

    def test_decline_requires_a_reason(self):
        with self.assertRaises(ValidationError):
            decline_request(self.req, approver=self.admin.user, reason="   ")

    def test_a_request_cannot_be_approved_twice(self):
        approve_request(self.req, approver=self.admin.user, roles=[Role.DOCTOR], primary_department=self.dept)
        with self.assertRaises(ValidationError):
            approve_request(self.req, approver=self.admin.user, roles=[Role.DOCTOR], primary_department=self.dept)


class RoleAndStatusTests(TestCase):
    def setUp(self):
        ensure_counter()
        self.admin = staff_member("admin@hospital.local", Role.ADMIN)

    def test_expired_role_no_longer_grants_capability(self):
        staff = staff_member("nurse@hospital.local", Role.NURSE,
                             starts_on=date.today() - timedelta(days=10), ends_on=date.today() - timedelta(days=1))
        self.assertFalse(has_capability(staff.user, rules.Cap.SHIFT_CLOCK))

    def test_future_role_does_not_yet_grant_capability(self):
        staff = staff_member("nurse2@hospital.local", Role.NURSE, starts_on=date.today() + timedelta(days=3))
        self.assertFalse(has_capability(staff.user, rules.Cap.SHIFT_CLOCK))

    def test_deactivation_ends_roles_and_blocks_sign_in(self):
        staff = staff_member("leaver@hospital.local", Role.DOCTOR)
        deactivate_staff(staff, actor=self.admin.user, reason="Resigned")
        staff.user.refresh_from_db()
        self.assertFalse(staff.user.is_active)
        self.assertEqual(staff.role_assignments.filter(revoked_at__isnull=True).count(), 0)

    def test_only_superuser_can_grant_admin_role(self):
        target = staff_member("target@hospital.local", Role.RECEPTION)
        with self.assertRaises(PermissionDenied):
            grant_role(target, role=Role.ADMIN, starts_on=date.today(), granter=self.admin.user)


class LoginRoutingTests(TestCase):
    def setUp(self):
        ensure_counter()

    def test_superuser_without_staff_record_goes_to_admin_dashboard(self):
        root = superuser()
        self.assertEqual(post_login_destination(root), reverse("dashboards:overview"))

    def test_clinical_staff_go_to_clock_in(self):
        staff = staff_member("doc2@hospital.local", Role.DOCTOR)
        self.assertEqual(post_login_destination(staff.user), reverse("clocking:clock_in"))

    def test_admin_without_clinical_role_goes_to_admin_dashboard(self):
        staff = staff_member("adm2@hospital.local", Role.ADMIN)
        self.assertEqual(post_login_destination(staff.user), reverse("dashboards:overview"))


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class OtpSignInTests(TestCase):
    def setUp(self):
        ensure_counter()
        self.staff = staff_member("sign@hospital.local", Role.DOCTOR)

    def test_password_then_email_code_then_clock_in(self):
        client = Client()
        response = client.post(reverse("staff:login"), {"email": "sign@hospital.local", "password": "pass-12345-ok"})
        self.assertRedirects(response, reverse("staff:otp"))
        self.assertFalse(client.session.get("_auth_user_id"))
        code = mail.outbox[-1].body.split("code is ")[1][:6]
        response = client.post(reverse("staff:otp"), {"code": code})
        self.assertRedirects(response, reverse("clocking:clock_in"))
        self.assertEqual(int(client.session["_auth_user_id"]), self.staff.user.pk)

    def test_wrong_code_does_not_sign_in(self):
        client = Client()
        client.post(reverse("staff:login"), {"email": "sign@hospital.local", "password": "pass-12345-ok"})
        client.post(reverse("staff:otp"), {"code": "000000"})
        self.assertNotIn("_auth_user_id", client.session)

    def test_logout_does_not_clock_out(self):
        from clocking.models import ShiftSession
        client = Client()
        client.force_login(self.staff.user)
        ShiftSession.objects.create(staff=self.staff, role=Role.DOCTOR, started_at=timezone.now())
        client.post(reverse("staff:logout"))
        self.assertEqual(ShiftSession.objects.filter(status="OPEN").count(), 1)
