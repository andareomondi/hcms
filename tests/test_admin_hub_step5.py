"""Step 5 administration hub: top tasks, superuser-only rules link, pending decisions, health, search, changelog."""
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from administration.views import visible_sections
from rules import Role

from tests.helpers import staff_member


class AdminHubTests(TestCase):
    def setUp(self):
        self.admin = staff_member("adm@hospital.local", Role.ADMIN).user
        self.nurse = staff_member("nurse@hospital.local", Role.NURSE).user

    def test_hub_puts_the_four_top_tasks_first(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("administration:hub"))
        self.assertEqual(response.status_code, 200)
        titles = [c["title"] for c in response.context["top"]]
        self.assertEqual(titles, ["Approve staff registrations", "Change prices", "Manage wards and beds",
                                  "Browser approvals"])

    def test_rules_editor_is_for_superusers_only(self):
        admin_titles = [s["title"] for s in visible_sections(self.admin)]
        self.assertNotIn("Rules editor", admin_titles)
        superuser = get_user_model().objects.create_superuser("root@hospital.local", "x" * 14)
        self.assertIn("Rules editor", [s["title"] for s in visible_sections(superuser)])

    def test_data_manager_card_is_in_app_and_for_admins_and_superusers(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("administration:hub"))
        self.assertContains(response, reverse("administration:data_index"))
        self.assertNotContains(response, 'href="/admin/"')
        superuser = get_user_model().objects.create_superuser("root2@hospital.local", "x" * 14)
        self.client.force_login(superuser)
        self.assertContains(self.client.get(reverse("administration:hub")), "Open the data manager")

    def test_nurse_sees_only_cards_that_open_for_them(self):
        """A card is offered only when its page accepts the user, so nothing on the hub leads to a 403."""
        self.client.force_login(self.nurse)
        response = self.client.get(reverse("administration:hub"))
        for section in response.context["top"] + response.context["cards"]:
            self.assertEqual(self.client.get(reverse(section["url"])).status_code, 200, section["title"])

    def test_hub_shows_pending_decisions_and_health(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("administration:hub"))
        labels = [p["label"] for p in response.context["pending"]]
        self.assertIn("Patient change requests", labels)
        self.assertIn("health", response.context)
        self.assertIn("scheduler_running", response.context["health"])

    def test_search_finds_staff_by_employee_id(self):
        self.client.force_login(self.admin)
        employee = self.admin.staff_profile.employee_id
        response = self.client.get(reverse("administration:hub"), {"q": employee})
        self.assertTrue(any(s.employee_id == employee for s in response.context["results"]["staff"]))

    def test_changelog_records_price_changes(self):
        from billing import services as b
        from billing.models import ConsultationFee
        fee = ConsultationFee.objects.get(encounter_type="ROUTINE")
        b.set_price(self.admin, fee, "1234", "Testing the changelog")
        self.client.force_login(self.admin)
        response = self.client.get(reverse("administration:hub"))
        self.assertIn("billing.price_changed", [e.action for e in response.context["changes"]])
