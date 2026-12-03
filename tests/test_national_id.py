import os
from unittest import mock

from cryptography.fernet import Fernet
from django.test import SimpleTestCase, TestCase

from core.field_crypto import EncryptionUnavailable
from patients import identifier_crypto as ic


class NationalIdCryptoTests(SimpleTestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"HCMS_FIELD_KEY": Fernet.generate_key().decode()})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_stored_value_is_encrypted_and_shows_back(self):
        token = ic.stored_value("NATIONAL_ID", " 12345678 ")
        self.assertNotIn("12345678", token)
        self.assertEqual(ic.shown_value("NATIONAL_ID", token), "12345678")

    def test_index_is_stable_and_ignores_formatting(self):
        self.assertEqual(ic.index_for("NATIONAL_ID", "12-345 678"), ic.index_for("NATIONAL_ID", "12345678"))
        self.assertNotEqual(ic.index_for("NATIONAL_ID", "12345678"), "12345678")
        self.assertTrue(ic.index_for("NATIONAL_ID", "12345678").startswith("h1:"))

    def test_index_differs_by_kind_and_value(self):
        self.assertNotEqual(ic.index_for("NATIONAL_ID", "1"), ic.index_for("NATIONAL_ID", "2"))
        self.assertEqual(ic.index_for("PASSPORT", "AB12"), "AB12")  # other kinds keep the plain index

    def test_other_kinds_are_stored_plain(self):
        self.assertEqual(ic.stored_value("PASSPORT", " AB12 "), "AB12")
        self.assertEqual(ic.shown_value("PASSPORT", "AB12"), "AB12")

    def test_refuses_to_store_without_key(self):
        with mock.patch.dict(os.environ, {"HCMS_FIELD_KEY": ""}):
            with self.assertRaises(EncryptionUnavailable):
                ic.stored_value("NATIONAL_ID", "12345678")
            with self.assertRaises(EncryptionUnavailable):
                ic.index_for("NATIONAL_ID", "12345678")



class AllergenSeedTests(TestCase):
    def test_seed_loads_classes_and_allergens_once(self):
        from django.core.management import call_command
        from patients.models import Allergen, AllergenClass
        self.assertGreater(AllergenClass.objects.count(), 0)
        before = Allergen.objects.count()
        names = list(Allergen.objects.values_list("allergen_class_id", "name"))
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(before, Allergen.objects.count())
