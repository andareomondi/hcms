"""Every page renders for the user it is meant for, and is refused to everyone else."""
from django.test import Client, TestCase
from django.urls import reverse

from rules import DeptKind, Role
from tests.helpers import department, ensure_counter, location, staff_member, superuser


class PageSmokeTests(TestCase):
    def setUp(self):
        ensure_counter()
        clinic = department("CLINIC", DeptKind.CLINICAL, "Clinic")
        location("CLIN-3", clinic)
        self.doc = staff_member("doc@hospital.local", Role.DOCTOR, dept=clinic)
        self.admin = staff_member("adm@hospital.local", Role.ADMIN, dept=clinic)
        self.root = superuser()

    def _get(self, name, user=None, args=None):
        client = Client()
        if user:
            client.force_login(user)
        return client.get(reverse(name, args=args or []))

    def test_public_pages(self):
        self.assertEqual(self._get("staff:login").status_code, 200)
        self.assertEqual(self._get("staff:register").status_code, 200)
        self.assertEqual(self._get("staff:register_done").status_code, 200)

    def test_clock_in_page_for_clinical_staff(self):
        response = self._get("clocking:clock_in", self.doc.user)
        self.assertContains(response, "Clock in")
        self.assertContains(response, "CLIN-3")

    def test_clock_in_page_refused_for_superuser(self):
        self.assertEqual(self._get("clocking:clock_in", self.root).status_code, 403)

    def test_personal_dashboard(self):
        self.assertEqual(self._get("dashboards:personal", self.doc.user).status_code, 200)

    def test_admin_dashboard_for_admin_and_superuser(self):
        self.assertContains(self._get("dashboards:admin", self.admin.user), 'id="c-coverage_by_location"')
        self.assertEqual(self._get("dashboards:overview", self.root).status_code, 200)

    def test_overview_is_personal_for_clinical_staff(self):
        response = self._get("dashboards:overview", self.doc.user)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'id="c-coverage_by_location"')

    def test_admin_pages(self):
        self.assertEqual(self._get("staff:queue", self.admin.user).status_code, 200)
        self.assertEqual(self._get("staff:list", self.admin.user).status_code, 200)
        self.assertEqual(self._get("clocking:locations", self.admin.user).status_code, 200)
        self.assertEqual(self._get("clocking:location_new", self.admin.user).status_code, 200)
        self.assertEqual(self._get("staff:detail", self.admin.user, [self.doc.pk]).status_code, 200)

    def test_admin_pages_refused_for_clinical_staff(self):
        self.assertEqual(self._get("staff:queue", self.doc.user).status_code, 403)
        self.assertEqual(self._get("clocking:locations", self.doc.user).status_code, 403)

    def test_patients_shell_requires_sign_in(self):
        self.assertEqual(self._get("patients:home").status_code, 302)
        self.assertEqual(self._get("patients:home", self.doc.user).status_code, 200)

    def test_home_routes_by_role(self):
        response = Client()
        response.force_login(self.doc.user)
        self.assertRedirects(response.get(reverse("home")), reverse("clocking:clock_in"))
        response.force_login(self.root)
        self.assertRedirects(response.get(reverse("home")), reverse("dashboards:overview"))
