from unittest import mock

from django.test import SimpleTestCase, override_settings

from core import jobs


class DailyBackupEncryptionTests(SimpleTestCase):
    @override_settings(DEBUG=False, HCMS_BACKUP_GPG_RECIPIENT="")
    @mock.patch("core.jobs.notify")
    @mock.patch("core.jobs.call_command")
    def test_refuses_to_back_up_without_a_recipient(self, call, notify):
        self.assertFalse(jobs.daily_db_backup.__wrapped__())
        call.assert_not_called()
        notify.assert_called()

    @override_settings(DEBUG=False, HCMS_BACKUP_GPG_RECIPIENT="backup@hospital.example")
    @mock.patch("core.jobs.call_command")
    def test_backup_is_encrypted_when_a_recipient_is_set(self, call):
        self.assertTrue(jobs.daily_db_backup.__wrapped__())
        call.assert_called_once_with("dbbackup", clean=True, encrypt=True)

    @override_settings(DEBUG=True, HCMS_BACKUP_GPG_RECIPIENT="")
    @mock.patch("core.jobs.call_command")
    def test_debug_may_run_without_a_recipient(self, call):
        self.assertTrue(jobs.daily_db_backup.__wrapped__())
        call.assert_called_once_with("dbbackup", clean=True, encrypt=True)
