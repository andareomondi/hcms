import base64
import json
from datetime import date, timedelta
from io import StringIO
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.urls import reverse

from licence import keys
from licence.models import InstalledLicence
from rules import Role
from tests.helpers import staff_member

TODAY = date(2027, 3, 10)


def new_key():
    private = Ed25519PrivateKey.generate()
    return private, keys.public_key_b64(private)


class TokenTests(TestCase):
    def setUp(self):
        self.private, self.public = new_key()

    def token(self, expires=TODAY + timedelta(days=30), **extra):
        return keys.make_token(self.private, hospital="Kirinyaga Hospital", expires=expires, max_users=40,
                               modules=["wards", "lab"], **extra)

    def test_a_signed_token_verifies_and_carries_its_contents(self):
        licence = keys.verify_token(self.token(), self.public)
        self.assertEqual(licence.hospital, "Kirinyaga Hospital")
        self.assertEqual(licence.max_users, 40)
        self.assertEqual(licence.modules, ["lab", "wards"])

    def test_a_changed_payload_is_refused(self):
        token = self.token()
        prefix, body, signature = token.split(".")
        payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        payload["expires"] = "2040-01-01"
        forged = base64.urlsafe_b64encode(json.dumps(payload).encode()).rstrip(b"=").decode()
        with self.assertRaises(keys.LicenceError):
            keys.verify_token(f"{prefix}.{forged}.{signature}", self.public)

    def test_a_key_from_another_vendor_is_refused(self):
        _, other_public = new_key()
        with self.assertRaises(keys.LicenceError):
            keys.verify_token(self.token(), other_public)

    def test_junk_is_refused(self):
        for junk in ("", "hello", "v1.only-one-part", "v9.a.b"):
            with self.assertRaises(keys.LicenceError):
                keys.verify_token(junk, self.public)


class StateTests(TestCase):
    def licence(self, expires):
        return keys.Licence(hospital="H", expires=expires, max_users=1)

    def test_active_before_expiry(self):
        status = keys.status_for(self.licence(TODAY + timedelta(days=30)), TODAY)
        self.assertEqual(status.state, keys.ACTIVE)
        self.assertEqual(status.message, "")

    def test_warning_in_the_last_seven_days(self):
        status = keys.status_for(self.licence(TODAY + timedelta(days=5)), TODAY)
        self.assertEqual(status.state, keys.ACTIVE)
        self.assertIn("expires", status.message)

    def test_grace_for_three_days_after_expiry(self):
        self.assertEqual(keys.status_for(self.licence(TODAY), TODAY).state, keys.ACTIVE)
        self.assertEqual(keys.status_for(self.licence(TODAY - timedelta(days=1)), TODAY).state, keys.GRACE)
        self.assertEqual(keys.status_for(self.licence(TODAY - timedelta(days=3)), TODAY).state, keys.GRACE)
        self.assertEqual(keys.status_for(self.licence(TODAY - timedelta(days=4)), TODAY).state, keys.READ_ONLY)

    def test_no_licence_is_locked(self):
        self.assertEqual(keys.status_for(None, TODAY).state, keys.LOCKED)


class EnforcementTests(TestCase):
    def setUp(self):
        self.private, self.public = new_key()
        self.superuser = staff_member("root@hospital.local", Role.ADMIN).user
        self.superuser.is_superuser = True
        self.superuser.save(update_fields=["is_superuser"])
        self.doctor = staff_member("doc@hospital.local", Role.DOCTOR).user
        self.settings_override = self.settings(LICENCE_PUBLIC_KEY=self.public)
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)

    def install(self, expires, *, by=None):
        token = keys.make_token(self.private, hospital="Kirinyaga Hospital", expires=expires, max_users=40)
        return InstalledLicence.objects.create(token=token, hospital="Kirinyaga Hospital", expires=expires,
                                               installed_by=by or self.superuser)

    def test_no_licence_locks_every_page_but_sign_in_and_the_licence_page(self):
        self.client.force_login(self.doctor)
        self.assertEqual(self.client.get("/patients/").status_code, 423)
        self.client.logout()
        self.assertEqual(self.client.get(reverse("staff:login")).status_code, 200)

    def test_a_tampered_installed_key_locks_the_system(self):
        row = self.install(date.today() + timedelta(days=30))
        row.token = row.token[:-4] + "AAAA"
        row.save(update_fields=["token"])
        self.client.force_login(self.doctor)
        self.assertEqual(self.client.get("/patients/").status_code, 423)

    def test_read_only_blocks_changes_and_printing_but_allows_viewing(self):
        self.install(date.today() - timedelta(days=10))
        self.client.force_login(self.doctor)
        self.assertNotEqual(self.client.get("/patients/").status_code, 423)
        self.assertEqual(self.client.post("/triage/call/", {}).status_code, 403)
        self.assertEqual(self.client.get("/billing/encounter/00000000-0000-0000-0000-000000000000/bill.pdf").status_code, 403)

    def test_grace_period_keeps_full_use(self):
        self.install(date.today() - timedelta(days=1))
        self.client.force_login(self.doctor)
        self.assertNotEqual(self.client.get("/patients/").status_code, 423)
        self.assertNotEqual(self.client.post("/triage/call/", {}).status_code, 403)

    def test_superuser_installs_a_valid_key_and_the_history_is_kept(self):
        token = keys.make_token(self.private, hospital="Kirinyaga Hospital",
                                expires=date.today() + timedelta(days=60), max_users=40)
        self.client.force_login(self.superuser)
        response = self.client.post(reverse("licence:install"), {"token": token})
        self.assertRedirects(response, reverse("licence:install"))
        self.assertEqual(InstalledLicence.objects.count(), 1)
        self.assertEqual(keys.current_status().state, keys.ACTIVE)

    def test_an_invalid_key_is_refused_and_nothing_is_saved(self):
        self.client.force_login(self.superuser)
        response = self.client.post(reverse("licence:install"), {"token": "v1.nope.nope"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(InstalledLicence.objects.count(), 0)

    def test_everyone_signed_in_sees_the_licence_and_terms_but_only_the_superuser_installs(self):
        self.install(date.today() + timedelta(days=30))
        self.client.force_login(self.doctor)
        page = self.client.get(reverse("licence:install"))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Kirinyaga Hospital")
        self.assertContains(page, "Terms of use")
        self.assertNotContains(page, 'name="token"')
        token = keys.make_token(self.private, hospital="Other", expires=date.today() + timedelta(days=60),
                                max_users=5)
        self.assertEqual(self.client.post(reverse("licence:install"), {"token": token}).status_code, 403)
        self.assertEqual(InstalledLicence.objects.count(), 1)

    def test_enforcement_is_off_without_a_public_key(self):
        with self.settings(LICENCE_PUBLIC_KEY=""):
            self.client.force_login(self.doctor)
            self.assertNotEqual(self.client.get("/patients/").status_code, 423)


class KeyLocationTests(TestCase):
    def test_linux_uses_the_user_config_folder_outside_the_project(self):
        from pathlib import Path
        from django.conf import settings as dj
        with patch("licence.keys.sys.platform", "linux"), patch.dict("os.environ", {"XDG_CONFIG_HOME": "/home/ops/.cfg"}):
            path = keys.key_path()
        self.assertEqual(path, Path("/home/ops/.cfg/hcms/licence/hcms-signing.pem"))
        self.assertFalse(str(path).startswith(str(dj.BASE_DIR)))

    def test_linux_defaults_to_dot_config_when_xdg_is_unset(self):
        from pathlib import Path
        with patch("licence.keys.sys.platform", "linux"), patch.dict("os.environ", {}, clear=True), \
                patch("licence.keys.Path.home", return_value=Path("/home/ops")):
            self.assertEqual(keys.key_path(), Path("/home/ops/.config/hcms/licence/hcms-signing.pem"))

    def test_macos_and_windows_fall_back_to_their_usual_folders(self):
        from pathlib import Path
        with patch("licence.keys.sys.platform", "darwin"), patch("licence.keys.Path.home", return_value=Path("/Users/ops")):
            self.assertEqual(keys.key_path(), Path("/Users/ops/Library/Application Support/hcms/licence/hcms-signing.pem"))
        with patch("licence.keys.sys.platform", "win32"), patch.dict("os.environ", {"APPDATA": "C:/Users/ops/AppData/Roaming"}):
            self.assertEqual(keys.key_path(), Path("C:/Users/ops/AppData/Roaming/hcms/licence/hcms-signing.pem"))


class KeyToolTests(TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        patcher = patch("licence.keys.key_directory", return_value=self.home / "licence")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_keygen_writes_the_key_to_the_key_folder_and_prints_the_public_key(self):
        import stat
        out = StringIO()
        call_command("licence_keygen", stdout=out)
        path = keys.key_path()
        self.assertTrue(path.is_file())
        self.assertIn("HCMS_LICENCE_PUBLIC_KEY=", out.getvalue())
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode) & 0o077, 0)

    def test_keygen_refuses_to_overwrite_an_existing_key(self):
        call_command("licence_keygen", stdout=StringIO())
        with self.assertRaises(CommandError):
            call_command("licence_keygen", stdout=StringIO())

    def test_issue_reads_the_key_from_the_key_folder_and_the_token_verifies(self):
        out = StringIO()
        call_command("licence_keygen", stdout=out)
        public = out.getvalue().split("HCMS_LICENCE_PUBLIC_KEY=")[1].strip()
        token = StringIO()
        with self.settings(LICENCE_PUBLIC_KEY=public):
            call_command("issue_licence", "--hospital", "Kirinyaga", "--expires", "2028-01-31",
                         "--max-users", "25", "--modules", "lab", stdout=token)
        licence = keys.verify_token(token.getvalue().strip(), public)
        self.assertEqual((licence.hospital, licence.expires.isoformat(), licence.max_users),
                         ("Kirinyaga", "2028-01-31", 25))

    def test_issue_without_a_key_says_to_run_keygen(self):
        with self.assertRaises(CommandError) as ctx:
            call_command("issue_licence", "--hospital", "Kirinyaga", "--expires", "2028-01-31",
                         "--max-users", "25", stdout=StringIO())
        self.assertIn("licence_keygen", str(ctx.exception))
