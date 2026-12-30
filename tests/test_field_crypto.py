import base64
import os
from unittest import mock

from cryptography.fernet import Fernet
from django.test import SimpleTestCase

from core import field_crypto as fc

KEY = base64.urlsafe_b64encode(os.urandom(32)).decode()


class GcmFieldTests(SimpleTestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ, {fc.KEY_ENV: KEY})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_round_trip_uses_the_gcm_format(self):
        token = fc.encrypt_text("Malaria, severe")
        self.assertTrue(token.startswith(fc.GCM_PREFIX))
        self.assertNotIn("Malaria", token)
        self.assertEqual(fc.decrypt_text(token), "Malaria, severe")

    def test_same_value_gives_different_ciphertext(self):
        self.assertNotEqual(fc.encrypt_text("Diabetes"), fc.encrypt_text("Diabetes"))

    def test_a_changed_ciphertext_is_refused(self):
        token = fc.encrypt_text("Hypertension")
        body = bytearray(base64.urlsafe_b64decode(token[len(fc.GCM_PREFIX):]))
        body[-1] ^= 0x01
        tampered = fc.GCM_PREFIX + base64.urlsafe_b64encode(bytes(body)).decode()
        self.assertEqual(fc.decrypt_text(tampered), "")

    def test_a_different_key_cannot_read_it(self):
        token = fc.encrypt_text("Asthma")
        with mock.patch.dict(os.environ, {fc.KEY_ENV: base64.urlsafe_b64encode(os.urandom(32)).decode()}):
            self.assertEqual(fc.decrypt_text(token), "")

    def test_legacy_fernet_values_still_decrypt(self):
        legacy_key = Fernet.generate_key().decode()
        with mock.patch.dict(os.environ, {fc.KEY_ENV: legacy_key}):
            legacy = Fernet(legacy_key.encode()).encrypt(b"Old record").decode()
        with mock.patch.dict(os.environ, {fc.KEY_ENV: legacy_key}):
            self.assertEqual(fc.decrypt_text(legacy), "Old record")

    def test_missing_key_refuses_to_store_plain_text(self):
        with mock.patch.dict(os.environ, {fc.KEY_ENV: ""}):
            with self.assertRaises(fc.EncryptionUnavailable):
                fc.encrypt_text("anything")

    def test_empty_values_stay_empty(self):
        self.assertEqual(fc.encrypt_text(""), "")
        self.assertEqual(fc.decrypt_text(""), "")
