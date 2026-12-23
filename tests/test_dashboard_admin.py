"""The admin dashboard must render even when a staff record has an employee ID that is not in
EMP-<role>-<number> form (for example one imported from another system or written by hand)."""
from django.test import Client, TestCase
from django.urls import reverse

from rules import DeptKind, Role
from staff.models import StaffMember
from tests.helpers import department, ensure_counter, location, staff_member


class AdminDashboardTests(TestCase):
    def setUp(self):
        ensure_counter()
        clinic = department("CLINIC", DeptKind.CLINICAL, "Clinic")
        location("CLIN-3", clinic)
        self.admin = staff_member("adm@hospital.local", Role.ADMIN, dept=clinic)
        self.doc = staff_member("doc@hospital.local", Role.DOCTOR, dept=clinic)

    def test_admin_dashboard_renders_with_a_legacy_employee_id(self):
        StaffMember.objects.filter(pk=self.doc.pk).update(employee_id="LEGACY1")
        client = Client()
        client.force_login(self.admin.user)
        response = client.get(reverse("dashboards:admin"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="c-employee_ids_by_role_code"')
