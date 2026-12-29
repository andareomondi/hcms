"""Scan file uploads: validation, SHA-256, DICOM preview, the protected file view, and the audit rows.

Files go to a temporary MEDIA_ROOT, so test runs never write into private_media/. The DICOM file is built
here with pydicom, so there are no binary fixtures in the repository.
"""
import hashlib
import io
import shutil
import tempfile
from unittest import mock

import numpy as np
import pydicom
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from PIL import Image
from pydicom.dataset import Dataset, FileDataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, SecondaryCaptureImageStorage, generate_uid

from billing import services as b
from core.models import AuditEvent
from access.audit_actions import AuditAction
from radiology import services as rd
from radiology.models import ImagingOrder, ImagingProcedure, ImagingStudy
from tests.test_clinical_modules import Base

REPORT = {"findings": "Normal liver.", "impression": "No abnormality."}


def png_bytes(size=(8, 8)):
    buf = io.BytesIO()
    Image.new("RGB", size, (120, 40, 200)).save(buf, format="PNG")
    return buf.getvalue()


def jpeg_bytes(size=(8, 8)):
    buf = io.BytesIO()
    Image.new("RGB", size, (10, 200, 30)).save(buf, format="JPEG")
    return buf.getvalue()


def dicom_bytes(rows=16, cols=16, window=None):
    """A synthetic 16-bit grey-scale DICOM file with a preamble and the DICM marker."""
    meta = FileMetaDataset()
    meta.MediaStorageSOPClassUID = SecondaryCaptureImageStorage
    meta.MediaStorageSOPInstanceUID = generate_uid()
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    meta.ImplementationClassUID = generate_uid()
    ds = FileDataset("synthetic.dcm", Dataset(), file_meta=meta, preamble=b"\0" * 128)
    ds.is_little_endian = True
    ds.is_implicit_VR = False
    ds.SOPClassUID = SecondaryCaptureImageStorage
    ds.SOPInstanceUID = meta.MediaStorageSOPInstanceUID
    ds.Modality = "US"
    ds.Rows = rows
    ds.Columns = cols
    ds.BitsAllocated = 16
    ds.BitsStored = 16
    ds.HighBit = 15
    ds.PixelRepresentation = 0
    ds.SamplesPerPixel = 1
    ds.PhotometricInterpretation = "MONOCHROME2"
    ds.RescaleSlope = "2"
    ds.RescaleIntercept = "10"
    if window:
        ds.WindowCenter, ds.WindowWidth = window
    ds.PixelData = np.arange(rows * cols, dtype="<u2").reshape(rows, cols).tobytes()
    buf = io.BytesIO()
    pydicom.dcmwrite(buf, ds)
    return buf.getvalue()


class RadiologyFileTests(Base):
    def setUp(self):
        super().setUp()
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, True)
        override = override_settings(MEDIA_ROOT=media)
        override.enable()
        self.addCleanup(override.disable)
        self.us = ImagingProcedure.objects.create(code="US_ABD", name="Abdominal ultrasound", modality="US",
                                                  price="2500", uses_contrast=False)

    def performed_order(self):
        order = rd.order_imaging(self.doctor, self.enc, self.us, {"indication": "Right upper quadrant pain"})
        b.approve_charges(self.billing_officer, self.enc)
        if b.balance(self.enc) > 0:
            b.record_payment(self.billing_officer, self.enc, amount=str(b.balance(self.enc)), method="CASH")
        rd.arrive(self.radiologist, order)
        rd.perform(self.radiologist, order)
        return order

    def upload(self, content, name="scan.png", content_type="application/octet-stream"):
        return SimpleUploadedFile(name, content, content_type=content_type)

    def reported_with(self, content, name="scan.png"):
        """The image is uploaded on the study; the order stays performed until its report is written."""
        order = self.performed_order()
        rd.add_study(self.radiologist, order, upload=self.upload(content, name))
        return ImagingStudy.objects.get(order=order)

    def audit(self, action):
        return AuditEvent.objects.filter(action=action)

    # Hashing and storage

    def test_sha256_is_computed_over_the_stored_bytes(self):
        content = png_bytes()
        study = self.reported_with(content, "chest.png")
        self.assertEqual(study.file_sha256, hashlib.sha256(content).hexdigest())
        self.assertEqual(study.file_size, len(content))
        self.assertEqual(study.original_name, "chest.png")
        self.assertTrue(study.file.name.startswith("radiology/"))
        with study.file.open("rb") as handle:
            self.assertEqual(handle.read(), content)

    def test_check_upload_streams_the_hash(self):
        content = jpeg_bytes()
        kind, digest = rd.check_upload(self.upload(content, "ward.jpg"))
        self.assertEqual((kind, digest), ("JPEG", hashlib.sha256(content).hexdigest()))

    def test_pdf_and_dicom_are_accepted(self):
        pdf = b"%PDF-1.4\n%synthetic\n"
        self.assertEqual(rd.check_upload(self.upload(pdf, "report.pdf"))[0], "PDF")
        self.assertEqual(rd.check_upload(self.upload(dicom_bytes(), "ct.dcm"))[0], "DICOM")

    def test_same_name_uploaded_twice_keeps_both_files(self):
        first = self.reported_with(png_bytes((8, 8)), "same.png")
        second_order = self.performed_order()
        rd.add_study(self.radiologist, second_order, upload=self.upload(png_bytes((9, 9)), "same.png"))
        second = ImagingStudy.objects.get(order=second_order)
        self.assertNotEqual(first.pk, second.pk)
        self.assertNotEqual(first.file.name, second.file.name)
        self.assertNotEqual(first.file_sha256, second.file_sha256)
        first.refresh_from_db()
        self.assertEqual(first.file_sha256, hashlib.sha256(png_bytes((8, 8))).hexdigest())

    # Rejection

    def test_bad_type_is_rejected_and_nothing_is_written(self):
        order = self.performed_order()
        with self.assertRaises(rd.RadiologyError):
            rd.add_study(self.radiologist, order, upload=self.upload(b"MZ not a scan", "tool.exe"))
        order.refresh_from_db()
        self.assertEqual(order.status, "PERFORMED")
        self.assertFalse(ImagingStudy.objects.filter(order=order).exists())
        self.assertFalse(order.reports.exists())

    def test_damaged_png_is_rejected(self):
        with self.assertRaises(rd.RadiologyError):
            rd.check_upload(self.upload(b"\x89PNG\r\n\x1a\n" + b"garbage" * 20, "broken.png"))

    def test_png_content_under_a_jpeg_name_is_still_checked_by_its_own_bytes(self):
        kind, _ = rd.check_upload(self.upload(png_bytes(), "photo.jpg"))
        self.assertEqual(kind, "PNG")

    def test_oversize_is_rejected(self):
        with mock.patch.object(rd, "MAX_UPLOAD_BYTES", 100):
            with self.assertRaises(rd.RadiologyError):
                rd.check_upload(self.upload(png_bytes((64, 64)), "big.png"))

    def test_the_real_limit_is_500_megabytes(self):
        self.assertEqual(rd.MAX_UPLOAD_BYTES, 500 * 1024 * 1024)

    def test_empty_file_is_rejected(self):
        with self.assertRaises(rd.RadiologyError):
            rd.check_upload(self.upload(b"", "empty.pdf"))

    # DICOM preview

    def test_dicom_preview_renders_png_from_synthetic_file(self):
        study = self.reported_with(dicom_bytes(window=(30, 60)), "ct.dcm")
        preview = rd.dicom_preview_png(study)
        image = Image.open(io.BytesIO(preview))
        self.assertEqual(image.format, "PNG")
        self.assertEqual(image.size, (16, 16))

    def test_dicom_preview_uses_min_max_without_window(self):
        study = self.reported_with(dicom_bytes(), "ct.dcm")
        image = Image.open(io.BytesIO(rd.dicom_preview_png(study)))
        pixels = np.asarray(image)
        self.assertEqual(int(pixels.min()), 0)
        self.assertEqual(int(pixels.max()), 255)

    def test_damaged_dicom_gives_a_plain_error(self):
        study = self.reported_with(b"\0" * 128 + b"DICM" + b"not really dicom", "bad.dcm")
        with self.assertRaises(rd.RadiologyError):
            rd.dicom_preview_png(study)

    # The protected view and audit

    def test_view_serves_the_file_with_its_type_and_audits_it(self):
        study = self.reported_with(png_bytes(), "chest.png")
        self.client.force_login(self.radiologist)
        response = self.client.get(reverse("radiology:study_file", args=[study.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/png")
        self.assertIn("inline", response.get("Content-Disposition", "inline"))
        self.assertEqual(b"".join(response.streaming_content), png_bytes())
        self.assertEqual(self.audit(AuditAction.RADIOLOGY_FILE_VIEWED).count(), 1)

    def test_download_is_an_attachment_and_audited_as_download(self):
        study = self.reported_with(png_bytes(), "chest.png")
        self.client.force_login(self.radiologist)
        response = self.client.get(reverse("radiology:study_file", args=[study.pk]) + "?download=1")
        self.assertEqual(response.status_code, 200)
        self.assertIn("attachment", response["Content-Disposition"])
        self.assertIn("chest.png", response["Content-Disposition"])
        self.assertEqual(self.audit(AuditAction.RADIOLOGY_FILE_DOWNLOADED).count(), 1)

    def test_dicom_view_returns_a_png_preview(self):
        study = self.reported_with(dicom_bytes(window=(30, 60)), "ct.dcm")
        self.client.force_login(self.radiologist)
        response = self.client.get(reverse("radiology:study_file", args=[study.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/png")

    def test_upload_is_recorded_in_the_audit_trail(self):
        study = self.reported_with(png_bytes(), "chest.png")
        event = self.audit(AuditAction.RADIOLOGY_FILE_UPLOADED).get()
        self.assertIn(study.file_sha256, event.detail["description"])

    def test_capability_is_enforced_by_the_service(self):
        study = self.reported_with(png_bytes(), "chest.png")
        with self.assertRaises(PermissionDenied):
            rd.authorise_study_view(self.reception, study)
        self.assertFalse(self.audit(AuditAction.RADIOLOGY_FILE_VIEWED).exists())

    def test_capability_is_enforced_by_the_view(self):
        study = self.reported_with(png_bytes(), "chest.png")
        self.client.force_login(self.reception)
        response = self.client.get(reverse("radiology:study_file", args=[study.pk]))
        self.assertEqual(response.status_code, 403)
        self.assertFalse(self.audit(AuditAction.RADIOLOGY_FILE_VIEWED).exists())

    def test_anonymous_request_is_sent_to_sign_in(self):
        study = self.reported_with(png_bytes(), "chest.png")
        response = self.client.get(reverse("radiology:study_file", args=[study.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(self.audit(AuditAction.RADIOLOGY_FILE_VIEWED).exists())
