"""Administrators can create service prices in the UI and link them to catalogues. Nothing is priced by code constants."""
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse

from billing import services as billing
from billing.models import PriceItem, PriceRevision
from billing.services import BillingError
from radiology import services as rd
from tests.test_clinical_modules import Base


class PriceCreationTests(Base):
    def test_admin_adds_an_x_ray_price_with_a_first_history_row(self):
        item = billing.create_price_item(self.admin, "xray-chest", "Chest X-ray", "1500", "Hospital tariff 2026")
        self.assertEqual(item.code, "XRAY-CHEST")
        self.assertEqual(item.amount, Decimal("1500.00"))
        self.assertEqual(PriceRevision.objects.filter(item=item).count(), 1)

    def test_duplicate_code_negative_price_and_missing_reason_are_refused(self):
        billing.create_price_item(self.admin, "CT-HEAD", "CT head", "12000", "tariff")
        with self.assertRaises(BillingError):
            billing.create_price_item(self.admin, "ct-head", "CT head again", "12000", "tariff")
        with self.assertRaises(BillingError):
            billing.create_price_item(self.admin, "MRI", "MRI", "-1", "tariff")
        with self.assertRaises(BillingError):
            billing.create_price_item(self.admin, "US", "Ultrasound", "4000", "  ")

    def test_only_price_managers_can_create_prices(self):
        with self.assertRaises(PermissionDenied):
            billing.create_price_item(self.nurse, "X", "Thing", "10", "tariff")

    def test_created_price_can_be_linked_to_an_imaging_procedure_and_ordered(self):
        item = billing.create_price_item(self.admin, "XRAY-CHEST", "Chest X-ray", "1500", "tariff")
        proc = rd.save_procedure(self.admin, {"code": "CXR", "name": "Chest X-ray", "modality": "XR",
                                              "body_part": "Chest", "price_item": str(item.pk), "active": True})
        self.assertEqual(proc.price_item, item)

    def test_prices_page_shows_the_add_form_to_price_managers(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("billing:prices"))
        self.assertContains(response, "Add a service price")
        self.client.force_login(self.nurse)
        self.assertEqual(self.client.get(reverse("billing:prices")).status_code, 403)
