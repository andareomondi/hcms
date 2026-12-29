"""Imaging worklist: each form that takes input opens in a modal dialog. The tests check the dialog and trigger
markup, that every form still posts to its existing URL, and that the server still refuses roles without
radiology rights. Browser behaviour (focus, Escape, small screens) is not covered here."""
from decimal import Decimal
from unittest import mock

from django.urls import reverse

from billing import services as b
from radiology import services as rd
from radiology.models import ImagingProcedure
from rules.rules import Cap
from tests.test_clinical_modules import Base


class RadiologyModalTests(Base):
    def setUp(self):
        super().setUp()
        self.us = ImagingProcedure.objects.create(code="US_ABD", name="Abdominal ultrasound", modality="US",
                                                  price=Decimal("2500"), uses_contrast=False)
        self.order = rd.order_imaging(self.doctor, self.enc, self.us, {"indication": "Right upper quadrant pain"})

    def page(self, user=None, params=None):
        self.client.force_login(user or self.radiologist)
        response = self.client.get(reverse("radiology:worklist"), params or {})
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def assert_dialog(self, content, dlg):
        pk = self.order.pk
        self.assertIn(f'aria-labelledby="dlg-{dlg}-{pk}"', content)
        self.assertIn(f'id="dlg-{dlg}-{pk}"', content)

    def performed(self):
        b.approve_charges(self.billing_officer, self.enc)
        rd.approve_credit(self.billing_officer, self.order, "Insured, claim pending")
        rd.arrive(self.radiologist, self.order)
        rd.perform(self.radiologist, self.order)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "PERFORMED")

    def reported(self):
        self.performed()
        rd.report(self.radiologist, self.order, {"findings": "Normal liver", "impression": "No acute change"})
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "REPORTED")

    def test_authorised_radiologist_sees_modal_triggers_and_dialog_markup(self):
        self.performed()
        content = self.page()
        self.assertIn('role="dialog"', content)
        self.assertIn('aria-modal="true"', content)
        self.assertIn('x-data="rwlDialog()"', content)
        self.assertIn('aria-haspopup="dialog"', content)
        self.assertIn('@keydown.escape="closeDialog()"', content)
        self.assertIn('aria-label="Close"', content)
        self.assertIn("Write report for Ann Wanjiru", content)
        self.assertIn("Upload images for Ann Wanjiru", content)
        self.assert_dialog(content, "report")
        self.assert_dialog(content, "study")

    def test_performed_study_keeps_report_and_record_study_form_urls(self):
        self.performed()
        content = self.page()
        self.assertIn(reverse("radiology:action", args=[self.order.pk]), content)
        self.assertIn(reverse("radiology:add_study", args=[self.order.pk]), content)
        self.assertIn('enctype="multipart/form-data"', content)
        self.assertIn('name="findings" required', content)
        self.assertNotIn(reverse("radiology:cancel", args=[self.order.pk]), content)

    def test_reported_study_opens_verify_dialog_with_its_reason_field(self):
        self.reported()
        content = self.page()
        self.assert_dialog(content, "verify")
        self.assertIn(f'id="verify-reason-{self.order.pk}"', content)
        self.assertIn('value="verify"', content)

    def test_released_study_opens_amend_dialog(self):
        self.reported()
        rd.verify(self.radiologist2, self.order)
        rd.release(self.radiologist2, self.order)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "RELEASED")
        content = self.page(params={"status": "RELEASED"})
        self.assert_dialog(content, "amend")
        self.assertIn('value="amend"', content)
        self.assertIn("Amend (new version)", content)

    def test_cancel_and_credit_dialogs_render_for_the_roles_that_hold_those_rights(self):
        # The radiologist role holds neither RADIOLOGY_ORDER nor BILLING_CREDIT, so the view hides both.
        # Here the view's capability check is widened for the test only; the services still enforce the rights.
        b.approve_charges(self.billing_officer, self.enc)
        from radiology import views as rviews
        real = rviews.has_capability

        def widened(user, cap):
            return True if cap in (Cap.RADIOLOGY_ORDER, Cap.BILLING_CREDIT) else real(user, cap)

        with mock.patch.object(rviews, "has_capability", side_effect=widened):
            content = self.page()
        self.assert_dialog(content, "cancel")
        self.assert_dialog(content, "credit")
        self.assertIn(reverse("radiology:cancel", args=[self.order.pk]), content)
        self.assertIn(reverse("radiology:approve_credit", args=[self.order.pk]), content)
        self.assertIn("Keep order", content)

    def test_radiologist_without_order_or_credit_rights_gets_no_cancel_or_credit_dialog(self):
        b.approve_charges(self.billing_officer, self.enc)
        content = self.page()
        self.assertNotIn(reverse("radiology:cancel", args=[self.order.pk]), content)
        self.assertNotIn(reverse("radiology:approve_credit", args=[self.order.pk]), content)

    def test_state_tabs_and_study_list_are_kept(self):
        content = self.page()
        self.assertIn('aria-label="Filter orders by state"', content)
        self.assertIn("Study files", content)

    def test_role_without_radiology_rights_gets_403(self):
        self.client.force_login(self.reception)
        self.assertEqual(self.client.get(reverse("radiology:worklist")).status_code, 403)
