"""Each priced record holds its own price. Every change is kept in its history, with who and why.
A catalogue user can set the first price of a record. Changing an existing price needs billing's
price capability and a reason."""
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.urls import reverse

from billing import services as billing
from billing.services import BillingError
from radiology import services as rd
from tests.test_clinical_modules import Base


def procedure_data(**over):
    data = {"code": "CXR", "name": "Chest X-ray", "modality": "XR", "body_part": "Chest", "active": True}
    data.update(over)
    return data


class RecordPriceTests(Base):
    def test_first_price_is_set_by_the_catalogue_and_recorded_in_history(self):
        proc = rd.save_procedure(self.radiologist, procedure_data(price="1500"))
        self.assertEqual(proc.price, Decimal("1500"))
        self.assertEqual(proc.history.count(), 1)

    def test_changing_a_price_needs_billing_rights_and_a_reason(self):
        proc = rd.save_procedure(self.admin, procedure_data(price="1500", price_reason="Hospital tariff 2026"))
        with self.assertRaises(PermissionDenied):
            rd.save_procedure(self.radiologist, procedure_data(price="2000", price_reason="Try"), proc)
        with self.assertRaises(ValidationError):
            rd.save_procedure(self.admin, procedure_data(price="2000", price_reason=""), proc)

    def test_each_change_is_kept_with_who_and_why(self):
        proc = rd.save_procedure(self.admin, procedure_data(price="1500", price_reason="Tariff"))
        billing.set_price(self.admin, proc, "1800", "Inflation review")
        proc.refresh_from_db()
        self.assertEqual(proc.price, Decimal("1800"))
        latest = proc.history.first()
        self.assertEqual(latest.price, Decimal("1800"))
        self.assertEqual(latest.history_change_reason, "Inflation review")
        self.assertEqual(latest.history_user, self.admin)
        self.assertEqual(proc.history.count(), 2)

    def test_bad_amounts_and_unchanged_prices_are_refused(self):
        proc = rd.save_procedure(self.admin, procedure_data(price="1500", price_reason="Tariff"))
        for amount in ("-1", "abc"):
            with self.assertRaises(BillingError):
                billing.set_price(self.admin, proc, amount, "Test")
        with self.assertRaises(BillingError):
            billing.set_price(self.admin, proc, "1500", "Same")

    def test_only_price_managers_can_change_prices_from_the_prices_page(self):
        proc = rd.save_procedure(self.admin, procedure_data(price="1500", price_reason="Tariff"))
        with self.assertRaises(PermissionDenied):
            billing.set_price(self.nurse, proc, "1", "Nope")

    def test_prices_page_lists_records_and_has_no_separate_add_form(self):
        rd.save_procedure(self.admin, procedure_data(price="1500", price_reason="Tariff"))
        self.client.force_login(self.admin)
        response = self.client.get(reverse("billing:prices"))
        self.assertContains(response, "Chest X-ray")
        self.assertNotContains(response, "Add a service price")
        self.client.force_login(self.nurse)
        self.assertEqual(self.client.get(reverse("billing:prices")).status_code, 403)
