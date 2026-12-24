"""The stock screen shows the figures, states and forms it must, and hides what the server would refuse."""
from datetime import timedelta

from django.urls import reverse
from django.utils import timezone

from pharmacy.models import StockBatch
from tests.test_clinical_modules import Base

SOON = (timezone.localdate() + timedelta(days=30)).isoformat()
LATER = (timezone.localdate() + timedelta(days=400)).isoformat()


class PharmacyStockUITests(Base):
    def setUp(self):
        super().setUp()
        self.med = self.medicine("PARA", reorder_level="10")
        self.stock(self.med, "BATCH-SOON", SOON, 4)   # low stock and expiring soon

    def test_pharmacist_sees_medicine_batch_and_states(self):
        self.client.force_login(self.pharmacist)
        response = self.client.get(reverse("pharmacy:stock"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Paracetamol")
        self.assertContains(response, "BATCH-SOON")
        self.assertContains(response, "Low stock")
        self.assertContains(response, "Expiring soon")
        self.assertContains(response, "days left")
        self.assertContains(response, reverse("pharmacy:change_stock", args=[self.med.batches.first().pk]))

    def test_pharmacist_without_receive_sees_no_receive_form(self):
        self.client.force_login(self.pharmacist)
        response = self.client.get(reverse("pharmacy:stock"))
        self.assertNotContains(response, reverse("pharmacy:receive", args=[self.med.pk]))
        self.assertContains(response, "Only a pharmacy manager can receive stock.")

    def test_manager_sees_receive_and_approve_controls(self):
        self.client.force_login(self.manager)
        response = self.client.get(reverse("pharmacy:stock"))
        self.assertContains(response, reverse("pharmacy:receive", args=[self.med.pk]))
        self.assertContains(response, 'name="batch_number"')
        self.assertContains(response, 'name="expiry_date"')

    def test_out_of_stock_and_expired_states_render(self):
        # The service refuses past dates, so the fixture receives a future batch and then backdates it.
        old = self.stock(self.med, "BATCH-OLD", SOON, 1)
        StockBatch.objects.filter(pk=old.pk).update(expiry_date=timezone.localdate() - timedelta(days=5))
        self.medicine("EMPTY", generic_name="Amoxicillin")
        self.client.force_login(self.manager)
        response = self.client.get(reverse("pharmacy:stock"))
        self.assertContains(response, "Expired 5 days ago")
        self.assertContains(response, "already expired")
        self.assertContains(response, "Out of stock")
        self.assertContains(response, "Amoxicillin")

    def test_role_without_stock_capability_gets_403(self):
        reception = self.reception
        self.client.force_login(reception)
        response = self.client.get(reverse("pharmacy:stock"))
        self.assertEqual(response.status_code, 403)
