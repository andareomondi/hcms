"""Settings-controlled two-person verification, scan uploads on the study, and the rule that a doctor with
patients assigned cannot clock out, be auto-closed, or be deactivated."""
import io
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from clocking.models import ShiftSession
from clocking.services import auto_close_overdue, clock_out
from lab import services as lab
from notifications.models import Notification
from radiology import services as rd
from radiology.models import ImagingStudy
from rules import NotifKind
from staff import services as staff_services
from tests.helpers import settle, second_verifier
from tests.test_clinical_modules import Base
from triage import services as t


def png(name="scan.png"):
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), "white").save(buf, "PNG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/png")


class VerificationSettingTests(Base):
    def procedure(self):
        return rd.save_procedure(self.radiologist, {"code": "XRCH", "name": "Chest X-ray", "modality": "XR",
                                                    "price": "2500.00", "active": True})

    def performed_order(self):
        order = rd.order_imaging(self.doctor, self.enc, self.procedure(),
                                 {"indication": "Cough and fever", "priority": "ROUTINE"})
        settle(self.billing_officer, self.enc)
        rd.arrive(self.radiologist, order)
        rd.perform(self.radiologist, order)
        return order

    def test_lab_second_person_is_off_by_default_and_follows_the_setting(self):
        self.assertFalse(lab.second_verifier_required())
        with second_verifier():
            self.assertTrue(lab.second_verifier_required())

    def test_radiologist_may_verify_own_report_when_the_setting_is_off(self):
        order = self.performed_order()
        rd.report(self.radiologist, order, {"findings": "Clear", "impression": "Normal"})
        rd.verify(self.radiologist, order)
        order.refresh_from_db()
        self.assertEqual(order.status, "VERIFIED")
        self.assertTrue(rd.current_report(order).self_verified)

    def test_radiologist_may_not_verify_own_report_without_reason_when_the_setting_is_on(self):
        order = self.performed_order()
        rd.report(self.radiologist, order, {"findings": "Clear", "impression": "Normal"})
        with second_verifier(), self.assertRaises(ValidationError):
            rd.verify(self.radiologist, order)


class StudyUploadTests(Base):
    def setUp(self):
        super().setUp()
        self.proc = rd.save_procedure(self.radiologist, {"code": "XRCH", "name": "Chest X-ray", "modality": "XR",
                                                         "price": "2500.00", "active": True})
        self.order = rd.order_imaging(self.doctor, self.enc, self.proc, {"indication": "Cough", "priority": "ROUTINE"})
        settle(self.billing_officer, self.enc)
        rd.arrive(self.radiologist, self.order)
        rd.perform(self.radiologist, self.order)

    def test_images_are_uploaded_on_the_study(self):
        study = rd.add_study(self.radiologist, self.order, upload=png())
        self.assertTrue(study.file)
        self.assertEqual(study.original_name, "scan.png")
        self.assertEqual(study.dicom_reference, "")

    def test_a_study_needs_a_file_or_an_imaging_reference(self):
        with self.assertRaises(ValidationError):
            rd.add_study(self.radiologist, self.order)
        ref = rd.add_study(self.radiologist, self.order, dicom_reference="1.2.840.99")
        self.assertEqual(ImagingStudy.objects.filter(order=self.order, file="").count(), 1)
        self.assertEqual(ref.dicom_reference, "1.2.840.99")

    def test_report_takes_no_file_any_more(self):
        import inspect
        self.assertNotIn("upload", inspect.signature(rd.report).parameters)


class HandoverBeforeClockOutTests(Base):
    def session(self):
        return ShiftSession.objects.get(staff=self.doctor.staff_profile, status="OPEN")

    def test_clock_out_is_refused_while_patients_are_assigned(self):
        with self.assertRaises(ValidationError) as ctx:
            clock_out(self.session())
        self.assertIn("1 patient(s) assigned", str(ctx.exception))
        self.assertEqual(self.session().status, "OPEN")

    def test_clock_out_works_once_the_consultation_is_closed(self):
        entry = self.consulting()
        t.complete(self.doctor, entry)
        session = self.session()
        clock_out(session)
        session.refresh_from_db()
        self.assertEqual(session.status, "CLOSED")

    def test_automatic_close_is_deferred_and_the_doctor_is_told_once(self):
        session = self.session()
        ShiftSession.objects.filter(pk=session.pk).update(started_at=timezone.now() - timedelta(hours=16))
        self.assertEqual(auto_close_overdue(), [])
        self.assertEqual(self.session().status, "OPEN")
        auto_close_overdue()
        self.assertEqual(Notification.objects.filter(recipient=self.doctor,
                                                     kind=NotifKind.CLOCKOUT_DEFERRED).count(), 1)

    def test_deactivation_is_refused_while_patients_are_assigned(self):
        with self.assertRaises(ValidationError):
            staff_services.deactivate_staff(self.doctor.staff_profile, actor=self.admin, reason="Left the hospital")
        self.doctor.refresh_from_db()
        self.assertTrue(self.doctor.is_active)


class SettingsLinkTests(Base):
    def test_settings_is_in_the_administration_sidebar_and_the_search(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("handbook:index"))
        self.assertContains(response, 'href="%s"' % reverse("core:settings"))
        self.assertContains(response, "Settings")


class StudyForDoctorTests(Base):
    def setUp(self):
        super().setUp()
        proc = rd.save_procedure(self.radiologist, {"code": "XRCH", "name": "Chest X-ray", "modality": "XR",
                                                    "price": "2500.00", "active": True})
        self.order = rd.order_imaging(self.doctor, self.enc, proc, {"indication": "Cough", "priority": "ROUTINE"})
        settle(self.billing_officer, self.enc)
        rd.arrive(self.radiologist, self.order)
        rd.perform(self.radiologist, self.order)
        self.study = rd.add_study(self.radiologist, self.order, upload=png())

    def test_doctor_on_the_visit_can_open_the_uploaded_image(self):
        self.client.force_login(self.doctor)
        response = self.client.get(reverse("radiology:study_file", args=[self.study.pk]))
        self.assertEqual(response.status_code, 200)

    def test_doctor_with_the_full_record_can_open_it_from_the_patient_file(self):
        self.client.force_login(self.other_doctor)
        response = self.client.get(reverse("radiology:study_file", args=[self.study.pk]))
        self.assertEqual(response.status_code, 200)

    def test_nurse_off_the_visit_cannot_open_it(self):
        self.client.force_login(self.nurse)
        response = self.client.get(reverse("radiology:study_file", args=[self.study.pk]))
        self.assertEqual(response.status_code, 403)

    def test_consultation_room_lists_the_uploaded_file(self):
        self.consulting()
        self.client.force_login(self.doctor)
        response = self.client.get(reverse("doctors_portal:consultation", args=[self.enc.pk]))
        self.assertContains(response, reverse("radiology:study_file", args=[self.study.pk]))
        self.assertContains(response, "scan.png")


class PatientFileImageTests(StudyForDoctorTests):
    def test_patient_file_shows_the_uploaded_file_to_a_doctor_on_the_visit(self):
        self.client.force_login(self.doctor)
        response = self.client.get(reverse("patients:file", args=[self.patient.pk]))
        self.assertContains(response, reverse("radiology:study_file", args=[self.study.pk]))
        self.assertContains(response, "scan.png")

    def test_patient_file_gives_no_link_to_a_nurse_who_is_not_on_the_visit(self):
        self.client.force_login(self.nurse)
        response = self.client.get(reverse("patients:file", args=[self.patient.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, reverse("radiology:study_file", args=[self.study.pk]))


class PatientFileEmbedTests(StudyForDoctorTests):
    def test_patient_file_embeds_the_image_itself(self):
        self.client.force_login(self.doctor)
        url = reverse("radiology:study_file", args=[self.study.pk])
        response = self.client.get(reverse("patients:file", args=[self.patient.pk]))
        self.assertContains(response, f'<img src="{url}"')

    def test_patient_file_embeds_a_pdf_in_a_frame(self):
        self.study.original_name = "report-scan.pdf"
        self.study.save(update_fields=["original_name"])
        self.client.force_login(self.doctor)
        url = reverse("radiology:study_file", args=[self.study.pk])
        response = self.client.get(reverse("patients:file", args=[self.patient.pk]))
        self.assertContains(response, f'<iframe src="{url}"')
        self.assertNotContains(response, f'<img src="{url}"')

    def test_patient_file_prints_the_scan_without_the_buttons(self):
        self.client.force_login(self.doctor)
        response = self.client.get(reverse("patients:file", args=[self.patient.pk]))
        self.assertContains(response, "scan-embed")
        self.assertContains(response, "no-print")

    def test_nurse_off_the_visit_sees_no_embedded_file(self):
        self.client.force_login(self.nurse)
        url = reverse("radiology:study_file", args=[self.study.pk])
        response = self.client.get(reverse("patients:file", args=[self.patient.pk]))
        self.assertNotContains(response, f'src="{url}"')
