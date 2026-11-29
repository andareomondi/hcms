"""Email delivery: console fallback, encrypted password, and the superuser page."""
import os
from unittest import mock

from cryptography.fernet import Fernet
from django.core import mail as django_mail
from django.test import Client, TestCase, override_settings

from access.testing import make_staff
from core import mail
from core.models import MailCredential

SMTP_SETTINGS = {"mode": "smtp", "username": "hcms.sender@gmail.com", "relay_host": "smtp.gmail.com",
                 "relay_port": 587, "from_address": "", "otp_minutes": 2}


class EmailDeliveryTests(TestCase):
    def setUp(self):
        self.key = Fernet.generate_key().decode()
        env = mock.patch.dict(os.environ, {mail.KEY_ENV: self.key})
        env.start()
        self.addCleanup(env.stop)

    def test_console_mode_is_used_by_default(self):
        with mock.patch("rules.email_settings", return_value={**SMTP_SETTINGS, "mode": "console"}):
            self.assertEqual(mail.mode_in_effect()[0], "console")

    def test_smtp_without_a_password_falls_back_to_the_console(self):
        with mock.patch("rules.email_settings", return_value=SMTP_SETTINGS):
            mode, reason = mail.mode_in_effect()
        self.assertEqual(mode, "console")
        self.assertIn("password", reason)

    def test_smtp_without_the_key_falls_back_to_the_console(self):
        with mock.patch.dict(os.environ, {mail.KEY_ENV: ""}):
            with mock.patch("rules.email_settings", return_value=SMTP_SETTINGS):
                self.assertEqual(mail.mode_in_effect()[0], "console")

    def test_password_is_stored_encrypted_and_reads_back(self):
        admin = make_staff(admin=True)
        mail.store_password("abcd efgh ijkl mnop", admin)
        row = MailCredential.objects.get(pk=1)
        self.assertNotIn("abcd", row.password_enc)
        self.assertEqual(mail._saved_password(), "abcd efgh ijkl mnop")

    def test_saving_a_password_without_the_key_is_refused(self):
        with mock.patch.dict(os.environ, {mail.KEY_ENV: ""}):
            with self.assertRaises(mail.EmailConfigError):
                mail.store_password("x", make_staff(admin=True))

    def test_smtp_mode_connects_with_the_account_credentials(self):
        mail.store_password("app-password-123", make_staff(admin=True))
        with mock.patch("rules.email_settings", return_value=SMTP_SETTINGS), \
                mock.patch("core.mail.get_connection") as connect:
            mail.send("Subject", "Body", ["someone@hospital.local"])
        kwargs = connect.call_args.kwargs
        self.assertEqual(kwargs["backend"], mail.SMTP)
        self.assertEqual(kwargs["username"], "hcms.sender@gmail.com")
        self.assertEqual(kwargs["password"], "app-password-123")
        self.assertTrue(kwargs["use_tls"])

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_console_send_does_not_raise(self):
        with mock.patch("rules.email_settings", return_value={**SMTP_SETTINGS, "mode": "console"}):
            self.assertEqual(mail.send("Hello", "Body", ["a@hospital.local"]), 1)


class EmailSettingsPageTests(TestCase):
    def test_only_a_superuser_sees_the_page(self):
        staff = make_staff()
        client = Client()
        client.force_login(staff)
        self.assertEqual(client.get("/settings/email/").status_code, 403)

    def test_superuser_saves_a_password_and_it_is_not_echoed(self):
        admin = make_staff(admin=True)
        client = Client()
        client.force_login(admin)
        with mock.patch.dict(os.environ, {mail.KEY_ENV: Fernet.generate_key().decode()}):
            response = client.post("/settings/email/", {"action": "save_password", "password": "secret-app-pw"})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(MailCredential.objects.filter(pk=1).exists())
        self.assertNotContains(response, "secret-app-pw")

    def test_test_send_goes_to_the_superuser(self):
        admin = make_staff(admin=True)
        client = Client()
        client.force_login(admin)
        with mock.patch("rules.email_settings", return_value={**SMTP_SETTINGS, "mode": "console"}):
            client.post("/settings/email/", {"action": "test"})
        self.assertEqual([m.to for m in django_mail.outbox], [[admin.email]])
