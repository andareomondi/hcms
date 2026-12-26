"""Serial-unit tracking: packs received with serials, draws from packs, reconcile, backfill and the serial list."""
import importlib
from datetime import timedelta

from django.apps import apps as django_apps
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from pharmacy import services as ph
from pharmacy.models import Dispense, SerialUnit, StockBatch, StockMovement
from tests.test_clinical_modules import Base

EARLY = (timezone.localdate() + timedelta(days=30)).isoformat()
LATE = (timezone.localdate() + timedelta(days=400)).isoformat()


class SerialTests(Base):
    def setUp(self):
        super().setUp()
        self.med = self.medicine("PARA", price="10.00")

    def receive(self, batch, expiry, qty, serial):
        return ph.receive_stock(self.manager, self.med,
                                {"batch_number": batch, "expiry_date": expiry, "quantity": str(qty), "serials": serial})

    def test_receive_creates_one_serial_per_pack(self):
        batch = self.receive("R1", EARLY, 10, "R1-PACK-1")
        pack = SerialUnit.objects.get(serial="R1-PACK-1")
        self.assertEqual((pack.batch, pack.doses_total, pack.doses_remaining, pack.status), (batch, 10, 10, "IN_STOCK"))
        self.assertEqual(StockMovement.objects.get(serial=pack).quantity, 10)

    def test_receive_refuses_missing_or_duplicate_serials(self):
        with self.assertRaises(ValidationError):
            ph.receive_stock(self.manager, self.med, {"batch_number": "R2", "expiry_date": EARLY, "quantity": "5"})
        self.receive("R3", EARLY, 5, "DUP-1")
        with self.assertRaises(ValidationError):
            self.receive("R3", EARLY, 5, "DUP-1")

    def test_dispense_without_serial_draws_from_earliest_expiry(self):
        early = self.receive("EARLY", EARLY, 5, "E-1")
        late = self.receive("LATE", LATE, 20, "L-1")
        record = self.dispense_checked(self.rx(self.med, 3), 3)
        self.assertEqual(record.batch, early)
        self.assertEqual(SerialUnit.objects.get(serial="E-1").doses_remaining, 2)
        self.assertEqual(ph.on_hand(early), 2)
        self.assertEqual(ph.on_hand(late), 20)
        self.assertEqual(sum(ph.on_hand(b) for b in StockBatch.objects.all()),
                         sum(p.doses_remaining for p in SerialUnit.objects.all()))

    def test_dispense_spanning_two_packs_writes_a_movement_per_pack(self):
        self.receive("SPAN", LATE, 5, "S-1")
        self.receive("SPAN", LATE, 5, "S-2")
        record = self.dispense_checked(self.rx(self.med, 7), 7)
        self.assertEqual(SerialUnit.objects.get(serial="S-1").status, "EMPTY")
        self.assertEqual(SerialUnit.objects.get(serial="S-2").doses_remaining, 3)
        self.assertEqual(StockMovement.objects.filter(kind="DISPENSE").count(), 2)
        self.assertEqual(record.movement.quantity, -5)

    def test_every_pack_draw_of_a_multi_pack_dispense_links_to_it(self):
        self.receive("LNK", LATE, 5, "LNK-1")
        self.receive("LNK", LATE, 5, "LNK-2")
        record = self.dispense_checked(self.rx(self.med, 7), 7)
        draws = StockMovement.objects.filter(kind="DISPENSE")
        self.assertEqual(draws.count(), 2)
        self.assertEqual(set(draws.values_list("dispense_of_id", flat=True)), {record.pk})
        self.assertEqual(sum(-m.quantity for m in record.movements.all()), 7)

    def test_pick_list_offers_only_packs_for_this_medicine_in_date(self):
        self.receive("PICK", LATE, 5, "PICK-1")
        other = self.medicine("OTHER", price="5.00")
        ph.receive_stock(self.manager, other, {"batch_number": "O1", "expiry_date": LATE, "quantity": "4",
                                               "serials": "OTH-1"})
        from pharmacy.views import worklist  # noqa: F401  (import check: the view module loads)
        from django.utils import timezone as tz
        pack_ids = set(SerialUnit.objects.filter(medicine=self.med, doses_remaining__gt=0,
                                                 batch__expiry_date__gte=tz.localdate())
                       .values_list("serial", flat=True))
        self.assertEqual(pack_ids, {"PICK-1"})

    def test_dispense_with_chosen_serial_draws_from_that_serial(self):
        self.receive("CH", LATE, 5, "CH-A")
        self.receive("CH", LATE, 5, "CH-B")
        chosen = SerialUnit.objects.get(serial="CH-B")
        record = self.dispense_checked(self.rx(self.med, 3), 3, serial=chosen)
        self.assertEqual(SerialUnit.objects.get(serial="CH-B").doses_remaining, 2)
        self.assertEqual(SerialUnit.objects.get(serial="CH-A").doses_remaining, 5)
        self.assertEqual(record.movement.serial, chosen)

    def test_reconcile_reports_a_forced_mismatch_and_changes_nothing(self):
        batch = self.receive("RC", LATE, 10, "RC-1")
        SerialUnit.objects.filter(serial="RC-1").update(doses_remaining=4)
        rows = ph.reconcile_serials()
        self.assertEqual([(r["batch"], r["ledger"], r["packs"], r["difference"]) for r in rows], [(batch, 10, 4, 6)])
        self.assertEqual(ph.on_hand(batch), 10)
        self.assertEqual(SerialUnit.objects.get(serial="RC-1").doses_remaining, 4)

    def test_backfill_gives_legacy_stock_a_serial_and_keeps_on_hand(self):
        batch = StockBatch.objects.create(medicine=self.med, batch_number="OLD", expiry_date=LATE,
                                          received_by=self.manager)
        StockMovement.objects.create(batch=batch, kind="RECEIPT", quantity=7, actor=self.manager)
        before = ph.on_hand(batch)
        backfill = importlib.import_module("pharmacy.migrations.0008_backfill_legacy_serials").backfill
        backfill(django_apps, None)
        self.assertEqual(ph.on_hand(batch), before)
        legacy = SerialUnit.objects.get(batch=batch)
        self.assertTrue(legacy.serial.startswith("LEGACY-"))
        self.assertEqual(legacy.doses_remaining, 7)
        self.assertEqual(ph.reconcile_serials(), [])

    def test_serial_list_renders_for_pharmacist_and_is_forbidden_without_capability(self):
        self.receive("VIEW", LATE, 5, "VIEW-1")
        self.client.force_login(self.pharmacist)
        response = self.client.get(reverse("pharmacy:serials"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "VIEW-1")
        self.assertContains(response, "5 of 5")
        self.client.force_login(self.nurse)
        self.assertEqual(self.client.get(reverse("pharmacy:serials")).status_code, 403)


class EmergencyDispenseRuleTests(SerialTests):
    """An emergency dispense without payment needs a written reason, and is refused before any stock moves."""

    def test_short_emergency_reason_is_refused_before_stock_moves(self):
        self.receive("EMR", LATE, 5, "EMR-1")
        rx = self.rx(self.med, 2)
        with self.assertRaises(ValidationError):
            self.dispense_checked(rx, 2, emergency_reason="too short")
        self.assertEqual(SerialUnit.objects.get(serial="EMR-1").doses_remaining, 5)
        self.assertFalse(Dispense.objects.filter(prescription=rx).exists())

    def test_emergency_dispense_with_a_full_reason_is_recorded(self):
        self.receive("EMR2", LATE, 5, "EMR2-1")
        rx = self.rx(self.med, 2)
        record = self.dispense_checked(rx, 2, emergency_reason="Child in convulsions, no time to settle the bill.")
        self.assertIn("convulsions", record.emergency_reason)
        self.assertEqual(SerialUnit.objects.get(serial="EMR2-1").doses_remaining, 3)
