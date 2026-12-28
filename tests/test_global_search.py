"""Global search: only screens the person can open, and only patients they may view."""
from django.test import Client, TestCase
from django.urls import reverse

from hospital_system.navigation import build_nav
from rules import DeptKind, Role
from staff.permissions import capabilities_for_user
from tests.helpers import department, ensure_counter, staff_member


class GlobalSearchTests(TestCase):
    def setUp(self):
        ensure_counter()
        clinic = department("CLINIC", DeptKind.CLINICAL, "Clinic")
        self.nurse = staff_member("nurse@hospital.local", Role.NURSE, dept=clinic)
        self.admin = staff_member("adm@hospital.local", Role.ADMIN, dept=clinic)

    def search(self, user, q):
        client = Client()
        client.force_login(user)
        return client.get(reverse("global_search"), {"q": q})

    def openable_hrefs(self, user):
        request = type("R", (), {"path": "/"})()
        return {item["href"] for group in build_nav(request, capabilities_for_user(user))
                for item in group["items"]}

    def test_anonymous_users_are_sent_to_sign_in(self):
        response = Client().get(reverse("global_search"), {"q": "handbook"})
        self.assertEqual(response.status_code, 302)

    def test_short_queries_return_nothing(self):
        self.assertEqual(self.search(self.admin.user, "a").json(), {"screens": [], "patients": []})

    def test_screens_are_only_ones_the_person_can_open(self):
        for user in (self.nurse.user, self.admin.user):
            allowed = self.openable_hrefs(user)
            for query in ("handbook", "pa", "re", "st"):
                for hit in self.search(user, query).json()["screens"]:
                    self.assertIn(hit["href"], allowed, f"{user} sees {hit['href']} for {query!r}")

    def test_a_screen_is_found_by_its_label(self):
        hits = self.search(self.nurse.user, "handbook").json()["screens"]
        self.assertTrue(any(h["label"] == "Handbook" for h in hits))
