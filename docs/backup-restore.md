# Backups: encryption and restore

Daily backups (`core/jobs.py: daily_db_backup`) run `dbbackup --encrypt`, so the files on disk are GPG-encrypted.

## Set up (once per hospital)

1. On a secure, offline machine, create the backup key pair. Keep the private key off the server:
   `gpg --full-generate-key` (RSA 4096 or ed25519, no expiry or a planned rotation date).
2. Export the public key and add it to the server `.env`:
   `gpg --armor --export backup@hospital.example > backup-public.asc`
   `HCMS_BACKUP_GPG_RECIPIENT=backup@hospital.example`
3. Store the private key and its passphrase in two separate safes or with two trusted people.
4. Put backups on a separate disk or share, not the application folder:
   `HCMS_BACKUP_DIR=/srv/hcms-backups` (the folder must be owned by the service user, mode 0700).

The daily job refuses to write a backup outside `DEBUG` when `HCMS_BACKUP_GPG_RECIPIENT` is empty, and it notifies superusers.

## Restore

1. Copy the newest `*.psql.gpg` (or `*.gpg`) file from `HCMS_BACKUP_DIR` to the restore machine.
2. Decrypt and restore on a test database first:
   `python manage.py dbrestore --decrypt -i <file>.gpg -d default`
   (django-dbbackup asks for the GPG passphrase.)
3. Check the restored data, then repeat on production only after a clinician or the owner agrees.

## Rules

- Never store the private key on the application server.
- Test a restore at least once a quarter, and record the date.
- Backups hold patient data: treat them as clinical records (access control, retention, deletion only through the owner's process).
