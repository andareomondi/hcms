import os
from unittest import mock

from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from core.audit import log_action, verify_chain
from core.ip_crypto import decrypt_ip, encrypt_ip, mask_ip
from core.models import AuditEvent

KEY = Fernet.generate_key().decode()


@override_settings()
class AuditChainTests(TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"HCMS_FIELD_KEY": KEY})
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def test_chain_is_intact_after_writes(self):
        log_action(None, "TEST_ONE", detail={"x": 1})
        log_action(None, "TEST_TWO", detail={"x": 2})
        self.assertEqual(verify_chain(), (True, None))

    def test_altering_a_row_breaks_the_chain(self):
        log_action(None, "TEST_ONE", detail={"x": 1})
        row = log_action(None, "TEST_TWO", detail={"x": 2})
        AuditEvent.objects.filter(pk=row.pk).update(action="FORGED")  # bypasses save() on purpose
        ok, bad = verify_chain()
        self.assertFalse(ok)
        self.assertEqual(bad, str(row.pk))

    def test_existing_rows_cannot_be_saved_again(self):
        row = log_action(None, "TEST_ONE")
        with self.assertRaises(RuntimeError):
            row.save()


class IpCryptoTests(TestCase):
    def test_round_trip_and_ciphertext_is_not_the_ip(self):
        with mock.patch.dict(os.environ, {"HCMS_FIELD_KEY": KEY}):
            token = encrypt_ip("10.1.2.3")
            self.assertNotIn("10.1.2.3", token)
            self.assertEqual(decrypt_ip(token), "10.1.2.3")

    def test_no_key_means_no_ip_is_stored(self):
        with mock.patch.dict(os.environ, {"HCMS_FIELD_KEY": ""}):
            self.assertEqual(encrypt_ip("10.1.2.3"), "")

    def test_audit_rows_never_hold_plain_ip(self):
        with mock.patch.dict(os.environ, {"HCMS_FIELD_KEY": KEY}):
            row = log_action(None, "TEST_IP", detail={"ip": "10.9.8.7"})
        self.assertNotIn("10.9.8.7", str(row.detail))
        self.assertTrue(row.has_ip)
        self.assertNotIn("ip:", row.description)

    def test_masking(self):
        self.assertEqual(mask_ip("10.0.0.42"), "***.***.***.42")
        self.assertEqual(mask_ip("not-an-ip"), "hidden")




class AuditCsvTests(TestCase):
    def test_export_is_csv_and_leaves_out_ip(self):
        from django.test import RequestFactory
        from core.views import _audit_csv
        user = get_user_model().objects.create_superuser("auditor@example.test", "pw-long-enough-123")
        with mock.patch.dict(os.environ, {"HCMS_FIELD_KEY": KEY}):
            log_action(None, "TEST_IP", detail={"ip": "10.5.5.5", "note": "hello"})
            request = RequestFactory().get("/")
            request.user = user
            response = _audit_csv(request, AuditEvent.objects.all())
        body = response.content.decode()
        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn("TEST_IP", body)
        self.assertNotIn("10.5.5.5", body)
        self.assertTrue(AuditEvent.objects.filter(action="AUDIT_EXPORTED").exists())
