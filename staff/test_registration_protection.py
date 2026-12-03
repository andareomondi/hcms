"""Registration protection: honeypot, per-address rate limit, and browser revocation on deactivation."""
from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from access.models import AuthorisedBrowser
from access.testing import make_staff
from core.models import AuditEvent
from rules import Role
from staff.models import RegistrationRequest
from staff.services import deactivate_staff
from tests.helpers import staff_member

FORM = {"first_name": "New", "last_name": "Person", "email": "new@hospital.local", "national_id": "12345678",
        "password1": "a-long-pass-123", "password2": "a-long-pass-123"}


@override_settings(BROWSER_AUTHORISATION_ENFORCED=False)
@override_settings(ALLOW_STAFF_REGISTRATION=True)
class RegistrationProtectionTests(TestCase):
    def setUp(self):
        cache.clear()
        patcher = mock.patch("rules.registration_open", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = Client(REMOTE_ADDR="198.51.100.7")

    def test_a_normal_registration_creates_one_request(self):
        response = self.client.post("/staff/register/", FORM)
        self.assertRedirects(response, "/staff/register/received/", fetch_redirect_response=False)
        self.assertEqual(RegistrationRequest.objects.count(), 1)

    def test_honeypot_shows_success_and_creates_nothing(self):
        response = self.client.post("/staff/register/", {**FORM, "website": "http://spam.example"})
        self.assertRedirects(response, "/staff/register/received/", fetch_redirect_response=False)
        self.assertEqual(RegistrationRequest.objects.count(), 0)
        self.assertTrue(AuditEvent.objects.filter(action="registration.honeypot").exists())

    def test_sixth_attempt_from_one_address_is_refused(self):
        for _ in range(5):
            self.assertEqual(self.client.post("/staff/register/", {}).status_code, 200)
        response = self.client.post("/staff/register/", FORM)
        self.assertEqual(response.status_code, 429)
        self.assertEqual(RegistrationRequest.objects.count(), 0)
        self.assertTrue(AuditEvent.objects.filter(action="registration.rate_limited").exists())

    def test_the_form_has_the_hidden_field_and_no_role_choice(self):
        html = self.client.get("/staff/register/").content.decode()
        self.assertIn('name="website"', html)
        self.assertNotIn('name="role"', html)


class DeactivationRevokesBrowsersTests(TestCase):
    def test_deactivating_staff_revokes_their_approved_browsers(self):
        staff = staff_member("gone@hospital.local", Role.NURSE)
        admin = make_staff(admin=True)
        browser = AuthorisedBrowser.objects.create(
            user=staff.user, status=AuthorisedBrowser.ACTIVE, token_hash="a" * 64,
            public_key_jwk={"kty": "EC"}, expires_at=timezone.now() + timedelta(days=30))
        deactivate_staff(staff, actor=admin, reason="Left the hospital")
        browser.refresh_from_db()
        self.assertEqual(browser.status, AuthorisedBrowser.REVOKED)
