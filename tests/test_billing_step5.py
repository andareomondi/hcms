"""Step 5 billing: PDF bill, billing charts, unpaid-charge alert job."""
from decimal import Decimal

from billing import charts as billing_charts
from billing import services as b
from billing.pdf import bill_pdf
from core import jobs
from notifications.models import Notification

from .test_triage_billing import Base as BillingBase


class BillingStep5Tests(BillingBase):
    def setUp(self):
        super().setUp()
        from triage import services as t
        self.enc = t.open_encounter(self.reception, self.patient, encounter_type="ROUTINE", chief_complaint="Check")
        b.approve_charges(self.billing, self.enc)

    def test_pdf_bill_is_a_pdf_with_the_visit(self):
        content = bill_pdf(self.enc, "Ann Wanjiru")
        self.assertTrue(content.startswith(b"%PDF"))
        self.assertGreater(len(content), 500)

    def test_billing_charts_build_for_the_new_models(self):
        for key in ("aged_debtors", "revenue_by_service", "discounts_per_month", "refund_requests_by_status"):
            spec = billing_charts.BUILDERS[key](None)
            self.assertIn("type", spec, key)

    def test_aged_debtors_counts_only_owing_visits(self):
        owing = float(b.balance(self.enc))
        self.assertGreater(owing, 0)
        spec = billing_charts.aged_debtors(None)
        self.assertEqual(sum(spec["data"]["datasets"][0]["data"]), owing)
        b.record_payment(self.billing, self.enc, amount=str(owing), method="CASH")
        spec = billing_charts.aged_debtors(None)
        self.assertEqual(sum(spec["data"]["datasets"][0]["data"]), 0)

    def test_unpaid_alert_job_is_quiet_when_nobody_is_on_duty(self):
        self.assertEqual(jobs.unpaid_charge_alerts(), 0)
        self.assertFalse(Notification.objects.filter(kind="UNPAID_CHARGES").exists())

    def test_payments_are_recorded_against_the_account_balance(self):
        from billing.models import BillingAccount
        owing = b.balance(self.enc)
        if owing > 0:
            b.record_payment(self.billing, self.enc, amount=str(owing), method="CASH")
        account = BillingAccount.objects.get(patient=self.enc.patient)
        self.assertEqual(account.balance, b.balance(self.enc))
        self.assertEqual(account.balance, Decimal("0.00"))
