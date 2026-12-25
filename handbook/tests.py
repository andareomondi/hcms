"""The system handbook: sign-in required, every section reachable, and tables read from live rules."""
from django.test import Client, TestCase

from access.testing import make_staff
from rules import Cap
from hospital_system.navigation import GROUPS

from . import content


class HandbookAccessTests(TestCase):
    def test_handbook_requires_sign_in(self):
        for path in ("/handbook/", "/handbook/screens/", "/handbook/roles/"):
            response = Client().get(path)
            self.assertEqual(response.status_code, 302, path)
            self.assertIn("/staff/login/", response["Location"])


class HandbookPagesTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.client.force_login(make_staff(admin=True))

    def test_index_lists_every_section(self):
        body = self.client.get("/handbook/").content.decode()
        for section in content.SECTIONS:
            self.assertIn(f"/handbook/{section['slug']}/", body)

    def test_every_section_renders(self):
        for section in content.SECTIONS:
            response = self.client.get(f"/handbook/{section['slug']}/")
            self.assertEqual(response.status_code, 200, section["slug"])

    def test_unknown_section_is_not_found(self):
        self.assertEqual(self.client.get("/handbook/no-such-section/").status_code, 404)

    def test_every_named_screen_exists_in_navigation(self):
        known = {item["url"] for group in GROUPS for item in group["items"]}
        for section in content.SECTIONS:
            for name in section["screens"]:
                self.assertIn(name, known, f"{section['slug']} names an unknown screen {name}")

    def test_screens_page_lists_live_paths(self):
        body = self.client.get("/handbook/screens/").content.decode()
        self.assertIn("/patients/", body)
        self.assertIn("/access/browsers/", body)

    def test_roles_page_reads_capabilities_from_rules(self):
        response = self.client.get("/handbook/roles/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(Cap.PATIENT_VIEW, response.content.decode())
