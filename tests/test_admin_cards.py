"""Every administration card opens a page the user is allowed into: a card is shown only
when its target would accept that user."""
from django.test import Client, TestCase
from django.urls import reverse

from administration.views import visible_sections
from rules import DeptKind, Role
from tests.helpers import department, ensure_counter, staff_member, superuser


class AdministrationCardTests(TestCase):
    def setUp(self):
        ensure_counter()
        clinic = department("CLINIC", DeptKind.CLINICAL, "Clinic")
        self.admin = staff_member("adm@hospital.local", Role.ADMIN, dept=clinic)
        self.root = superuser("root@hospital.local")

    def test_rules_editor_card_hidden_when_settings_would_refuse(self):
        titles = [s["title"] for s in visible_sections(self.admin.user)]
        if "Rules editor" in titles:
            client = Client()
            client.force_login(self.admin.user)
            self.assertEqual(client.get(reverse("core:settings")).status_code, 200)

    def test_visible_cards_resolve_and_open_for_superuser(self):
        client = Client()
        client.force_login(self.root)
        for section in visible_sections(self.root):
            response = client.get(reverse(section["url"]))
            self.assertIn(response.status_code, (200, 302), section["title"])
