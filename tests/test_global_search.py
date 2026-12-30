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
        from hospital_system.search import PLACES
        request = type("R", (), {"path": "/"})()
        allowed = {item["href"] for group in build_nav(request, capabilities_for_user(user))
                   for item in group["items"]}
        caps = capabilities_for_user(user)
        for place in PLACES:
            if place.get("superuser") and not user.is_superuser:
                continue
            if place.get("caps") and not any(c in caps for c in place["caps"]):
                continue
            allowed.add(reverse(place["url"]))
        return allowed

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


class PlaceSearchTests(GlobalSearchTests):
    def hrefs(self, user, q):
        return [hit["href"] for hit in self.search(user, q).json()["screens"]]

    def test_licence_page_is_found_for_everyone(self):
        self.assertIn(reverse("licence:install"), self.hrefs(self.nurse.user, "licence"))

    def test_settings_found_by_keyword_for_admins_only(self):
        self.assertIn(reverse("core:settings"), self.hrefs(self.admin.user, "maker-checker"))
        self.assertNotIn(reverse("core:settings"), self.hrefs(self.nurse.user, "maker-checker"))

    def test_email_settings_are_superuser_only(self):
        self.assertNotIn(reverse("core:email_settings"), self.hrefs(self.admin.user, "email"))

    def test_terminal_only_features_are_not_listed(self):
        for query in ("demo", "demo mode"):
            for user in (self.nurse.user, self.admin.user):
                self.assertEqual(self.hrefs(user, query), [])
