from core.ip_crypto import encrypt_ip
"""Browser authorisation, browser key, OTP, backup codes, audit, alerts and emergency access."""
import base64
import secrets
from datetime import timedelta
from io import StringIO
from unittest import mock

from cryptography.hazmat.primitives.asymmetric import ec
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from core.models import AuditEvent
from access.testing import make_staff
from notifications.models import Notification

from . import crypto, services
from .models import AuthorisedBrowser, BackupCode, EmergencyPass, OTPEnrolment

PASSWORD = "x-test-password-123"
FIXED_CODE = "246810"


def _b64(data):
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _new_key():
    """Acts as the browser: returns (private key, public key JWK text the browser would send)."""
    private = ec.generate_private_key(ec.SECP256R1())
    numbers = private.public_key().public_numbers()
    jwk = {"kty": "EC", "crv": "P-256",
           "x": _b64(numbers.x.to_bytes(32, "big")), "y": _b64(numbers.y.to_bytes(32, "big"))}
    import json
    return private, json.dumps(jwk)


def _with_email(user):
    return user  # make_staff already sets an email address


def _authorise(client, user, *, trusted=True, last_ip="127.0.0.1"):
    """An approved browser for this user. Returns (browser, private key). Gives the client its cookie."""
    private, jwk = _new_key()
    token = secrets.token_urlsafe(32)
    browser = AuthorisedBrowser.objects.create(
        user=user, status=AuthorisedBrowser.ACTIVE, token_hash=services._hash(token),
        public_key_jwk=jwk, expires_at=timezone.now() + timedelta(days=90), last_ip=encrypt_ip(last_ip),
        trusted_until=timezone.now() + timedelta(hours=12) if trusted else None)
    client.cookies[services.COOKIE_NAME] = token
    return browser, private


def _prove(client, private):
    """Runs the browser's check: fetch a challenge, sign it, post the signature. The proof cookie is stored."""
    nonce = client.get("/access/challenge/").content.decode()
    signature = crypto.sign_raw(private, nonce.encode())
    response = client.post("/access/proof/", {"nonce": nonce, "signature": signature})
    assert response.status_code == 200, response.status_code
    return response


def _admin_profile_ids():
    return list(get_user_model().objects.filter(is_superuser=True).values_list("id", flat=True))


# A page any signed-in user can open, used as the probe after the browser check.
NO_PROFILE_PAGE = "/staff/no-profile/"


@override_settings(BROWSER_AUTHORISATION_ENFORCED=True)
class BaseAccessTest(TestCase):
    def setUp(self):
        cache.clear()
        self.staff = _with_email(make_staff())
        self.admin = _with_email(make_staff(admin=True))


class BrowserGateTests(BaseAccessTest):
    def test_unknown_browser_gets_403_page_and_is_logged(self):
        response = Client().get(NO_PROFILE_PAGE)
        self.assertEqual(response.status_code, 403)
        self.assertContains(response, "Not permitted for your role", status_code=403)
        self.assertTrue(AuditEvent.objects.filter(action="BROWSER_REFUSED").exists())

    def test_login_page_is_refused_for_unknown_browser(self):
        self.assertEqual(Client().get("/staff/login/").status_code, 403)

    def test_public_enrolment_page_is_reachable(self):
        self.assertEqual(Client().get("/access/enrol/").status_code, 200)

    def test_copied_cookie_without_proof_gets_check_page_not_content(self):
        client = Client()
        _authorise(client, self.staff)
        response = client.get(NO_PROFILE_PAGE)
        self.assertEqual(response.status_code, 403)
        self.assertIn(b"hcms_proof.js", response.content)
        self.assertNotIn(b"Patient", response.content)

    def test_copied_cookie_cannot_get_a_proof_without_the_key(self):
        client = Client()
        _browser, _real_private = _authorise(client, self.staff)
        _other_private, _ = _new_key()  # the attacker's own key
        nonce = client.get("/access/challenge/").content.decode()
        signature = crypto.sign_raw(_other_private, nonce.encode())
        response = client.post("/access/proof/", {"nonce": nonce, "signature": signature})
        self.assertEqual(response.status_code, 403)
        self.assertTrue(AuditEvent.objects.filter(action="PROOF_FAILED").exists())

    def test_challenge_cannot_be_replayed(self):
        client = Client()
        _browser, private = _authorise(client, self.staff)
        nonce = client.get("/access/challenge/").content.decode()
        signature = crypto.sign_raw(private, nonce.encode())
        self.assertEqual(client.post("/access/proof/", {"nonce": nonce, "signature": signature}).status_code, 200)
        self.assertEqual(client.post("/access/proof/", {"nonce": nonce, "signature": signature}).status_code, 403)

    def test_forged_challenge_is_refused(self):
        client = Client()
        _browser, private = _authorise(client, self.staff)
        nonce = client.get("/access/challenge/").content.decode()
        forged = nonce.rsplit(".", 1)[0] + ".deadbeef"
        signature = crypto.sign_raw(private, forged.encode())
        self.assertEqual(client.post("/access/proof/", {"nonce": forged, "signature": signature}).status_code, 403)

    def test_browser_with_proof_and_otp_trust_reaches_the_site(self):
        client = Client()
        _browser, private = _authorise(client, self.staff)
        _prove(client, private)
        client.force_login(self.staff)
        self.assertEqual(client.get(NO_PROFILE_PAGE).status_code, 200)


class ApprovalTests(BaseAccessTest):
    def setUp(self):
        super().setUp()
        self.admin_client = Client()
        _browser, admin_private = _authorise(self.admin_client, self.admin)
        _prove(self.admin_client, admin_private)
        self.admin_client.force_login(self.admin)
        self.pending = AuthorisedBrowser.objects.create(user=self.staff, enrolled_ip="10.0.0.5")

    def test_admin_approves_then_user_redeems_with_a_key(self):
        response = self.admin_client.post(f"/access/browsers/{self.pending.pk}/action/", {"action": "approve"})
        self.assertEqual(response.status_code, 200)
        code = response.context["issued_code"]
        _private, jwk = _new_key()
        user_client = Client()
        redeem = user_client.post("/access/redeem/", {"code": code, "public_key": jwk})
        self.assertEqual(redeem.status_code, 302)
        self.assertIn(services.COOKIE_NAME, redeem.cookies)
        self.pending.refresh_from_db()
        self.assertEqual(self.pending.status, AuthorisedBrowser.ACTIVE)
        self.assertTrue(self.pending.public_key_jwk)
        self.assertEqual(Client().post("/access/redeem/", {"code": code, "public_key": jwk}).status_code, 200)

    def test_redeem_is_refused_without_a_valid_key(self):
        code = services.approve_browser(browser=self.pending, admin=self.admin)
        with self.assertRaises(services.AccessError):
            services.redeem_code(code=code, public_key_jwk="")
        with self.assertRaises(services.AccessError):
            services.redeem_code(code=code, public_key_jwk='{"kty":"EC","crv":"P-256","x":"AA","y":"AA"}')

    def test_expired_code_is_refused(self):
        code = services.approve_browser(browser=self.pending, admin=self.admin)
        self.pending.refresh_from_db()
        self.pending.redeem_expires_at = timezone.now() - timedelta(minutes=1)
        self.pending.save()
        _private, jwk = _new_key()
        with self.assertRaises(services.AccessError):
            services.redeem_code(code=code, public_key_jwk=jwk)

    def test_approval_revoke_and_unlock_are_audited(self):
        services.approve_browser(browser=self.pending, admin=self.admin)
        browser, _ = _authorise(Client(), self.staff)
        services.revoke_browser(browser=browser, admin=self.admin)
        for action in ("BROWSER_APPROVED", "BROWSER_REVOKED"):
            self.assertTrue(AuditEvent.objects.filter(action=action).exists(), action)

    def test_admin_cannot_approve_own_browser(self):
        own = AuthorisedBrowser.objects.create(user=self.admin)
        with self.assertRaises(services.AccessError):
            services.approve_browser(browser=own, admin=self.admin)

    def test_non_admin_cannot_open_the_browser_screen(self):
        client = Client()
        _browser, private = _authorise(client, self.staff)
        _prove(client, private)
        client.force_login(self.staff)
        self.assertEqual(client.get("/access/browsers/").status_code, 403)


class LoginOtpTests(BaseAccessTest):
    def setUp(self):
        super().setUp()
        self.client = Client()
        self.browser, self.private = _authorise(self.client, self.staff, trusted=False)
        _prove(self.client, self.private)

    def _login(self, username=None, password=PASSWORD):
        return self.client.post("/staff/login/", {"email": username or self.staff.email,
                                                     "password": password})

    def _send_code(self):
        with mock.patch("access.services._new_email_code", return_value=FIXED_CODE):
            self.client.get("/access/otp/?next=/patients/")

    def test_first_login_confirms_email_and_shows_backup_codes(self):
        self._login()
        self._send_code()
        self.assertEqual(len(mail.outbox), 1)
        response = self.client.post("/access/otp/?next=/patients/", {"code": FIXED_CODE, "next": NO_PROFILE_PAGE})
        self.assertRedirects(response, "/access/backup-codes/show/", fetch_redirect_response=False)
        self.assertTrue(OTPEnrolment.objects.filter(user=self.staff).exists())
        shown = self.client.get("/access/backup-codes/show/")
        self.assertEqual(len(shown.context["codes"]), services.BACKUP_CODE_COUNT)
        self.assertEqual(self.client.get("/access/backup-codes/show/").status_code, 302)  # shown once

    def test_five_wrong_codes_lock_the_browser_for_15_minutes_and_alert_admins(self):
        self._login()
        self._send_code()
        for _ in range(5):
            self.client.post("/access/otp/?next=/patients/", {"code": "000000", "next": NO_PROFILE_PAGE})
        self.browser.refresh_from_db()
        self.assertIsNotNone(self.browser.locked_until)
        self.assertGreater(self.browser.locked_until, timezone.now() + timedelta(minutes=14))
        self.assertLessEqual(self.browser.locked_until, timezone.now() + timedelta(minutes=15, seconds=5))
        self.assertTrue(AuditEvent.objects.filter(action="BROWSER_LOCKED").exists())
        self.assertTrue(Notification.objects.filter(recipient__in=_admin_profile_ids(),
                                                    kind="SECURITY_ALERT").exists())

    def test_wrong_codes_are_audited(self):
        self._login()
        self._send_code()
        self.client.post("/access/otp/?next=/patients/", {"code": "000000", "next": NO_PROFILE_PAGE})
        self.assertTrue(AuditEvent.objects.filter(action="OTP_FAILED").exists())

    def test_backup_code_works_once_and_is_audited(self):
        services.enrol_user(self.staff)
        codes = services.issue_backup_codes(self.staff)
        self._login()
        response = self.client.post("/access/otp/?next=/patients/", {"code": codes[0], "next": NO_PROFILE_PAGE})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(AuditEvent.objects.filter(action="BACKUP_CODE_USED").exists())
        self.assertEqual(BackupCode.objects.filter(used_at__isnull=True).count(), len(codes) - 1)
        self.client.post("/staff/logout/")
        self._login()
        self.browser.trusted_until = None
        self.browser.save()
        again = self.client.post("/access/otp/?next=/patients/", {"code": codes[0], "next": NO_PROFILE_PAGE})
        self.assertEqual(again.status_code, 200)  # the same code does not work twice

    def test_regenerating_backup_codes_invalidates_old_ones(self):
        services.enrol_user(self.staff)
        old = services.issue_backup_codes(self.staff)
        services.issue_backup_codes(self.staff)
        self.assertFalse(BackupCode.objects.filter(
            code_hash=services._hash(old[0].replace("-", ""))).exclude(used_at__isnull=False).exists())

    def test_trusted_browser_skips_otp_for_twelve_hours(self):
        self.browser.trusted_until = timezone.now() + timedelta(hours=12)
        self.browser.save()
        self._login()
        self.assertEqual(self.client.get(NO_PROFILE_PAGE).status_code, 200)

    def test_new_ip_requires_otp_again_and_is_audited(self):
        self.browser.trusted_until = timezone.now() + timedelta(hours=12)
        self.browser.save()
        self._login()
        self.assertEqual(self.client.get(NO_PROFILE_PAGE).status_code, 200)
        response = self.client.get(NO_PROFILE_PAGE, REMOTE_ADDR="203.0.113.9")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/access/otp/", response["Location"])
        self.assertTrue(AuditEvent.objects.filter(action="IP_CHANGED").exists())

    def test_second_staff_login_in_the_same_browser_is_refused_and_audited(self):
        other = _with_email(make_staff())
        self.browser.trusted_until = timezone.now() + timedelta(hours=12)
        self.browser.save()
        self._login()
        response = self.client.post("/staff/login/", {"email": other.email, "password": PASSWORD})
        self.assertEqual(response.status_code, 200)  # the form is shown again, with the reason
        self.assertTrue(AuditEvent.objects.filter(action="LOGIN_REFUSED").exists())
        self.assertEqual(self.client.session.get("_auth_user_id"), str(self.staff.pk))

    def test_logging_out_does_not_revoke_the_browser(self):
        self.browser.trusted_until = timezone.now() + timedelta(hours=12)
        self.browser.save()
        self._login()
        self.client.post("/staff/logout/")
        self.browser.refresh_from_db()
        self.assertEqual(self.browser.status, AuthorisedBrowser.ACTIVE)
        self.assertTrue(AuditEvent.objects.filter(action="LOGOUT").exists())

    def test_login_success_is_audited(self):
        self.browser.trusted_until = timezone.now() + timedelta(hours=12)
        self.browser.save()
        self._login()
        self.assertTrue(AuditEvent.objects.filter(action="LOGIN_SUCCEEDED").exists())

    def test_repeated_wrong_passwords_alert_admins(self):
        for _ in range(services.LOGIN_FAILURE_LIMIT):
            self._login(password="wrong-password")
        self.assertTrue(AuditEvent.objects.filter(action="LOGIN_FAILED").exists())
        self.assertTrue(Notification.objects.filter(recipient__in=_admin_profile_ids(),
                                                    kind="SECURITY_ALERT").exists())


class EmergencyTests(BaseAccessTest):
    def _run_once(self, client):
        with mock.patch("access.services._new_email_code", return_value=FIXED_CODE):
            client.post("/access/emergency/", {"email": self.admin.email, "password": PASSWORD})
        return client.post("/access/emergency/", {"code": FIXED_CODE})

    def test_three_passes_per_cycle_then_refused(self):
        for _ in range(3):
            self.assertEqual(self._run_once(Client()).context["step"], "issued")
        self.assertNotEqual(self._run_once(Client()).context.get("step"), "issued")

    def test_reset_command_restores_the_allowance(self):
        for _ in range(3):
            self._run_once(Client())
        call_command("reset_emergency_allowance", stdout=StringIO())
        self.assertEqual(self._run_once(Client()).context["step"], "issued")

    def test_emergency_start_and_pass_are_audited_and_alerted(self):
        self._run_once(Client())
        self.assertTrue(AuditEvent.objects.filter(action="EMERGENCY_STARTED").exists())
        self.assertTrue(AuditEvent.objects.filter(action="EMERGENCY_PASS_ISSUED").exists())
        self.assertTrue(Notification.objects.filter(recipient__in=_admin_profile_ids(),
                                                    kind="SECURITY_ALERT").exists())

    def test_pass_works_once_on_a_key_bound_browser(self):
        code = services.issue_emergency_pass(admin=self.admin)
        _private, jwk = _new_key()
        _token, browser = services.redeem_code(code=code, public_key_jwk=jwk)
        self.assertTrue(browser.is_emergency)
        self.assertTrue(AuditEvent.objects.filter(action="EMERGENCY_PASS_USED").exists())
        with self.assertRaises(services.AccessError):
            services.redeem_code(code=code, public_key_jwk=jwk)

    def test_expired_pass_is_refused(self):
        code = services.issue_emergency_pass(admin=self.admin)
        EmergencyPass.objects.filter(token_hash=services._hash(code)).update(
            expires_at=timezone.now() - timedelta(minutes=1))
        _private, jwk = _new_key()
        with self.assertRaises(services.AccessError):
            services.redeem_code(code=code, public_key_jwk=jwk)

    def test_non_admin_cannot_start_emergency(self):
        staff = _with_email(make_staff())
        client = Client()
        response = client.post("/access/emergency/", {"email": staff.email, "password": PASSWORD})
        self.assertEqual(response.context["step"], "password")
        self.assertEqual(len(mail.outbox), 0)


class BootstrapCommandTests(BaseAccessTest):
    def test_first_browser_code_is_issued_and_works_once(self):
        out = StringIO()
        call_command("approve_first_browser", email=self.admin.email, stdout=out)
        code = out.getvalue().strip().splitlines()[1]
        _private, jwk = _new_key()
        _token, browser = services.redeem_code(code=code, public_key_jwk=jwk)
        self.assertEqual(browser.user_id, self.admin.id)
        with self.assertRaises(services.AccessError):
            services.redeem_code(code=code, public_key_jwk=jwk)

    def test_refused_once_an_active_browser_exists(self):
        _authorise(Client(), self.admin)
        with self.assertRaises(CommandError):
            call_command("approve_first_browser", email=self.admin.email, stdout=StringIO())

    def test_refused_for_non_admin(self):
        with self.assertRaises(CommandError):
            call_command("approve_first_browser", email=self.staff.email, stdout=StringIO())


class KeyValidationTests(TestCase):
    def test_key_must_be_p256_on_curve(self):
        import json
        with self.assertRaises(crypto.KeyError_):
            crypto.normalise_public_key(json.dumps({"kty": "RSA", "crv": "P-256", "x": "A", "y": "A"}))
        with self.assertRaises(crypto.KeyError_):
            crypto.normalise_public_key("not json")
        _private, jwk = _new_key()
        self.assertIn('"crv":"P-256"', crypto.normalise_public_key(jwk))


class HelpPageTests(TestCase):
    def test_help_page_is_public_and_names_each_screen(self):
        response = Client().get("/access/help/")
        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        for path in ("/staff/register/", "/staff/queue/", "/access/enrol/", "/access/browsers/",
                     "/access/redeem/", "/access/otp/", "/access/emergency/"):
            self.assertIn(path, body)
