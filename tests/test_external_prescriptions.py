"""External prescriptions (v1 port): setup, stock-short pre-fill, and the rule that the hospital never supplies,
dispenses, stocks or bills them."""
from django.core.exceptions import ValidationError
from django.urls import reverse

from access.audit_actions import AuditAction
from billing.models import Charge
from core.models import AuditEvent
from doctors_portal import services as d
from pharmacy import services as ph
from pharmacy.models import Dispense, Prescription, StockMovement
from pharmacy.services import PharmacyError, StockShortError
from tests.test_clinical_modules import FUTURE, Base

EXTERNAL = {"external_name": "Amoxil", "external_strength": "250mg", "external_form": "Capsule",
            "external_reason": "Formulary out of stock", "dose": "1 capsule", "frequency": "TDS",
            "duration_days": "5", "allergy_check_acknowledged": True}


class ExternalPrescriptionTests(Base):
    def test_formulary_path_is_unchanged_when_stock_is_available(self):
        entry = self.consulting()
        med = self.medicine()
        self.stock(med, "B1", FUTURE, 10)
        rx = d.prescribe(self.doctor, entry, med, {"dose": "1", "frequency": "BD", "duration_days": "2",
                                                   "quantity": "4"})
        self.assertEqual(rx.source, "FORMULARY")
        self.assertEqual(rx.medicine, med)

    def test_stock_short_refuses_formulary_and_prefills_external_from_the_view(self):
        entry = self.consulting()
        med = self.medicine()
        with self.assertRaises(StockShortError):
            d.prescribe(self.doctor, entry, med, {"dose": "1", "frequency": "BD", "duration_days": "2",
                                                  "quantity": "4"})
        self.assertFalse(Prescription.objects.filter(medicine=med).exists())
        self.client.force_login(self.doctor)
        self.client.post(reverse("doctors_portal:prescribe", args=[self.enc.pk]),
                         {"medication_id": str(med.pk), "dose": "1", "frequency": "BD", "duration_days": "2",
                          "quantity": "4", "route": "ORAL"})
        self.assertFalse(Prescription.objects.filter(medicine=med).exists())
        page = self.client.get(reverse("doctors_portal:consultation", args=[self.enc.pk]))
        prefill = page.context["prefill"]
        self.assertEqual(prefill["external_name"], "Paracetamol")
        self.assertEqual(prefill["frequency"], "BD")
        self.assertEqual(prefill["route"], "ORAL")
        self.assertIn("Hospital stock not available at prescribing", prefill["external_reason"])
        self.assertIsNone(self.client.session.get("prefill_external"))

    def test_external_needs_a_name(self):
        with self.assertRaises(ValidationError) as ctx:
            ph.prescribe_external(self.doctor, self.enc, dict(EXTERNAL, external_name=""))
        self.assertIn("external_name", ctx.exception.message_dict)

    def test_external_needs_the_allergy_acknowledgement(self):
        with self.assertRaises(ValidationError) as ctx:
            ph.prescribe_external(self.doctor, self.enc, dict(EXTERNAL, allergy_check_acknowledged=False))
        self.assertIn("allergy_check_acknowledged", ctx.exception.message_dict)
        self.assertFalse(Prescription.objects.filter(source="EXTERNAL").exists())

    def test_name_matching_a_formulary_medicine_needs_a_reason(self):
        self.medicine("PARA")  # generic name Paracetamol
        with self.assertRaises(ValidationError) as ctx:
            ph.prescribe_external(self.doctor, self.enc, dict(EXTERNAL, external_name="paracetamol",
                                                              external_reason=""))
        self.assertIn("external_reason", ctx.exception.message_dict)
        rx = ph.prescribe_external(self.doctor, self.enc, dict(EXTERNAL, external_name="paracetamol",
                                                               external_reason="Patient's own supply"))
        self.assertEqual(rx.source, "EXTERNAL")
        self.assertIsNone(rx.medicine)

    def test_external_creates_no_charge_or_stock_movement(self):
        med = self.medicine("PARA", price="10.00")
        self.stock(med, "B1", FUTURE, 10)
        charges = Charge.objects.count()
        movements = StockMovement.objects.count()
        ph.prescribe_external(self.doctor, self.enc, EXTERNAL)
        self.assertEqual(Charge.objects.count(), charges)
        self.assertEqual(StockMovement.objects.count(), movements)
        self.assertFalse(Dispense.objects.exists())

    def test_external_is_kept_off_the_dispense_worklist_and_cannot_be_dispensed(self):
        rx = ph.prescribe_external(self.doctor, self.enc, EXTERNAL)
        self.client.force_login(self.pharmacist)
        page = self.client.get(reverse("pharmacy:worklist"))
        self.assertNotIn(rx, list(page.context["page_obj"]))
        with self.assertRaises(PharmacyError):
            ph.confirm_check(self.pharmacist, rx)
        with self.assertRaises(PharmacyError):
            ph.dispense(self.pharmacist, rx, 1)

    def test_dispense_endpoint_rejects_external(self):
        rx = ph.prescribe_external(self.doctor, self.enc, EXTERNAL)
        self.client.force_login(self.pharmacist)
        self.client.post(reverse("pharmacy:dispense", args=[rx.pk]), {"quantity": "1"}, follow=True)
        self.assertFalse(Dispense.objects.filter(prescription=rx).exists())
        self.assertFalse(StockMovement.objects.exists())

    def test_external_does_not_block_discharge(self):
        from wards import services as w
        ph.prescribe_external(self.doctor, self.enc, EXTERNAL)
        self.assertEqual(w._open_clinical_items(self.enc), [])

    def test_acknowledgement_is_audited(self):
        rx = ph.prescribe_external(self.doctor, self.enc, EXTERNAL)
        event = AuditEvent.objects.get(action=AuditAction.EXTERNAL_PRESCRIPTION_ACKNOWLEDGED)
        self.assertIn("Amoxil", event.detail.get("description", ""))
        self.assertEqual(rx.external_acknowledged_by, self.doctor)
        self.assertIsNotNone(rx.external_acknowledged_at)

    def test_label_and_medication_list_show_external_status(self):
        ph.prescribe_external(self.doctor, self.enc, EXTERNAL)
        self.client.force_login(self.doctor)
        page = self.client.get(reverse("doctors_portal:consultation", args=[self.enc.pk]))
        self.assertContains(page, "External, not supplied or billed by the hospital")
        self.assertContains(page, "Formulary out of stock")
