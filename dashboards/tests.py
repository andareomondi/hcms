from django.test import TestCase
from django.urls import reverse

from dashboards import charts
from staff.models import StaffMember


class DashboardPageTests(TestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model
        self.admin = get_user_model().objects.create_superuser(
            email="root@example.test", password="a-long-test-password-123", first_name="Root", last_name="Admin")
        self.client.force_login(self.admin)

    def test_overview_has_no_charts_and_admin_dashboard_does(self):
        overview = self.client.get(reverse("dashboards:overview"))
        self.assertEqual(overview.status_code, 200)
        self.assertNotContains(overview, 'id="c-coverage_by_location"')
        admin = self.client.get(reverse("dashboards:admin"))
        self.assertEqual(admin.status_code, 200)
        self.assertContains(admin, 'id="c-coverage_by_location"')

    def test_every_builder_returns_chart_shape(self):
        for chart_id, builder in charts.BUILDERS.items():
            spec = builder(None)
            self.assertIn("type", spec, chart_id)
            self.assertIn("datasets", spec["data"], chart_id)

    def test_rules_and_role_guide_render(self):
        self.assertEqual(self.client.get(reverse("dashboards:rules")).status_code, 200)
        self.assertEqual(self.client.get(reverse("dashboards:role_guide")).status_code, 200)
