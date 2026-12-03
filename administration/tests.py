"""Administration hub: one place for configuration, each section shown only to the role allowed to change it."""
from django.test import TestCase
from django.urls import reverse

from billing.models import PriceItem
from rules import Cap, Role
from tests.test_clinical_modules import Base


class HubTests(Base):
    def test_admin_sees_every_configuration_section_with_real_counts(self):
        PriceItem.objects.create(code="XRAY", name="X-ray", amount=1500)
        self.client.force_login(self.admin)
        response = self.client.get(reverse("administration:hub"))
        self.assertEqual(response.status_code, 200)
        for title in ["Manage wards and beds", "Change prices", "Laboratory tests", "Imaging procedures",
                      "Surgery and theatres", "Staff and departments", "Audit log"]:
            self.assertContains(response, title)
        self.assertContains(response, f"{PriceItem.objects.count()} prices")

    def test_nurse_without_configuration_rights_cannot_open_the_hub(self):
        self.client.force_login(self.nurse)
        self.assertEqual(self.client.get(reverse("administration:hub")).status_code, 403)

    def test_hub_hides_sections_the_user_cannot_change(self):
        self.client.force_login(self.billing_officer)
        response = self.client.get(reverse("administration:hub"))
        self.assertContains(response, "Change prices")
        self.assertNotContains(response, "Manage wards and beds")

    def test_department_navigation_no_longer_lists_configuration_screens(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("dashboards:overview"))
        self.assertContains(response, reverse("administration:hub"))
        self.assertNotContains(response, reverse("radiology:catalogue"))
        self.assertNotContains(response, reverse("lab:catalogue"))
        self.assertNotContains(response, reverse("wards:setup"))
