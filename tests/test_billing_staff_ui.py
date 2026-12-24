"""UI checks for the billing encounter page and the staff list. Presentation only: these read what the server renders."""
from django.test import TestCase
from django.urls import reverse

from billing import services as b
from billing.models import Charge
from rules import Role
from tests.helpers import staff_member
from tests.test_triage_billing import Base
from triage import services as t


class BillingEncounterPageTests(Base):
    def setUp(self):
        super().setUp()
        self.enc = t.open_encounter(self.reception, self.patient, encounter_type="ROUTINE", chief_complaint="Check")
        b.approve_charges(self.billing, self.enc)

    def test_billing_user_sees_balance_and_each_charge_status(self):
        self.client.force_login(self.billing)
        response = self.client.get(reverse("billing:encounter", args=[self.enc.pk]))
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertIn("Outstanding", content)
        self.assertIn(f"KES {b.balance(self.enc):.2f}", content)
        charges = Charge.objects.filter(encounter=self.enc)
        self.assertTrue(charges.exists())
        for charge in charges:
            self.assertIn(charge.get_status_display(), content)

    def test_unauthorised_role_gets_403(self):
        nurse = staff_member("nurse-ui@hospital.local", Role.NURSE).user
        self.client.force_login(nurse)
        response = self.client.get(reverse("billing:encounter", args=[self.enc.pk]))
        self.assertEqual(response.status_code, 403)


class StaffListUiTests(TestCase):
    def test_staff_list_renders_for_admin(self):
        admin = staff_member("admin-ui@hospital.local", Role.ADMIN).user
        self.client.force_login(admin)
        response = self.client.get(reverse("staff:list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, admin.staff_profile.employee_id)
