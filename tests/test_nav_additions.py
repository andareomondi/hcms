"""Sidebar links added for parity: each shows for the right capability and its page answers the same way."""
from django.urls import reverse

from hospital_system.navigation import build_nav
from staff.permissions import capabilities_for_user
from tests.test_clinical_modules import Base

ADDED = ["Handover", "Labour board", "Prices", "Backup codes", "Staff directory", "Lab catalogue",
         "Imaging catalogue", "Locations", "Browser approvals", "Emergency access"]


class NavAdditionTests(Base):
    def _labels(self, user):
        request = type("R", (), {"path": "/"})()
        return {item["label"] for g in build_nav(request, capabilities_for_user(user)) for item in g["items"]}

    def test_admin_sees_every_added_link_except_the_clinical_one(self):
        labels = self._labels(self.admin)
        for label in ADDED:
            if label not in ("Handover", "Labour board"):
                self.assertIn(label, labels, label)
        self.assertNotIn("Handover", labels)  # admins do not hold clinical consult

    def test_doctor_sees_handover(self):
        self.assertIn("Handover", self._labels(self.doctor))

    def test_nurse_sees_only_capability_matched_added_links(self):
        labels = self._labels(self.nurse)
        self.assertIn("Backup codes", labels)
        self.assertIn("Labour board", labels)  # nurses hold the maternity capability
        for label in ["Staff directory", "Lab catalogue", "Imaging catalogue", "Locations",
                      "Browser approvals", "Emergency access", "Prices", "Handover"]:
            self.assertNotIn(label, labels, label)

    def test_admin_pages_open_for_admin_and_refuse_nurse(self):
        pages = ["staff:list", "lab:catalogue", "radiology:catalogue", "clocking:locations", "access:browsers",
                 "access:emergency", "billing:prices"]
        self.client.force_login(self.admin)
        for name in pages:
            self.assertNotEqual(self.client.get(reverse(name)).status_code, 404, name)
        self.client.force_login(self.nurse)
        for name in ["staff:list", "lab:catalogue", "radiology:catalogue", "clocking:locations", "billing:prices"]:
            self.assertIn(self.client.get(reverse(name)).status_code, (302, 403), name)

    def test_backup_codes_page_is_open_to_any_signed_in_staff(self):
        self.client.force_login(self.nurse)
        self.assertEqual(self.client.get(reverse("access:backup_codes")).status_code, 200)
