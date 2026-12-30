# HCMS: Hospital Clinical Management System

HCMS is a hospital clinical management system built as a Django modular monolith: one Django app per department, one PostgreSQL database, one permissions layer. It merges the legacy `hospital_cms` app (called "v1") with the `hcms_rebuild` foundation. Where both had a screen, the legacy screen and page flow are kept. The rebuild's rules, models, sign-in and tested code are kept as they were.

- **Goal:** a state-of-the-art hospital management system that mainstream hospitals can use, starting with a pilot in one department. Safety, audit and correct money handling come before speed.
- **Status:** the test suite passes. Several flows are still incomplete, and no screen has been checked in a real browser on this branch. The gaps are listed in `docs/TODO.md`.
- **Working notes for developers and AI assistants:** `CLAUDE.md` holds the rules that must not be broken, the current state, and how to work in this repo.
- **Build history:** `docs/progress-log.md` (what each increment built and left out) and `docs/parity-matrix.md` (what exists against the v1 plan).
- **Operations:** `docs/operations.md` (backups and restore, downtime, monitoring, deployment checklist).

## Contents

1. [What the system does](#what-the-system-does)
2. [Quick start with Docker](#quick-start-with-docker)
3. [Deploying the image](#deploying-the-image)
4. [Local setup without Docker](#local-setup-without-docker)
5. [Configuration reference](#configuration-reference)
6. [Licence](#licence)
7. [First run: accounts and test data](#first-run-accounts-and-test-data)
8. [Backups and restore](#backups-and-restore)
9. [Scheduler](#scheduler)
10. [Rules](#rules)
11. [Tests](#tests)
12. [Repository layout](#repository-layout)
13. [Troubleshooting and debugging](#troubleshooting-and-debugging)
14. [Not in this version](#not-in-this-version)
15. [Known limitations](#known-limitations)

## What the system does

**Access and staff**
- Email sign-in with a one-time code as the second factor. Idle timeout of one hour, with a warning before sign-out.
- Staff self-registration with admin approval, roles, employee IDs, and department assignment.
- Every capability is checked on the server. Templates only hide what the server already refuses.

**Patients**
- Registration, search across the registry, and a patient record with hospital number.
- National ID is encrypted at rest. The full number is shown only on an explicit click, and each reveal is audited.
- Merging duplicate records links them. It does not move visits or identifiers.
- Relationships between patients are recorded.

**Triage, doctors and nursing**
- Triage with priority, a queue, and long-wait alerts.
- Doctors' portal: consultation notes with templates, referrals, handover, and printable notes.
- Nursing observations with an early-warning score, and the medication administration record.

**Laboratory**
- Test catalogue, panels, reference ranges with age and sex rules, flagged results, payment check before collection, and printable labels.
- Results are paper-only. The system does not publish them to patients.

**Pharmacy**
- Prescriptions with allergy and interaction checks. Overrides need a reason.
- Stock in batches with expiry. Receiving, dispensing with a second check, emergency dispensing with a reason, and stock adjustments that need a second person.
- The interaction table is a starter set. It needs pharmacist review before use.

**Radiology**
- Orders and procedures with contrast flags. Payment check on arrival. Cancellation with a reason.
- Credit approvals. Unreported-scan alerts every 15 minutes.

**Wards and beds**
- Wards, bed types with bed-day prices, admission, transfers, and discharge that is blocked while a balance is owed.
- Bed days are posted by a scheduled job.

**Maternity**
- Pregnancy record for one female patient at a time. Antenatal visits. EDD from LMP when blank.
- Labour board with labour beds, admission to labour, and move to a ward bed (a doctor admits).
- Delivery is priced from the catalogue and billed to an open visit. Newborns are registered as patients at birth.
- Name correction for a newborn needs a second person with patient-correct rights.
- Vaccinations: 16-vaccine schedule generated at birth. Giving a dose draws one from pharmacy stock.
- The vaccine schedule is ported from the legacy app. It must be checked against the national schedule before use. No reminders are sent.

**Surgery**
- Theatres and the procedure catalogue. Booking creates a provisional charge. Theatre overlap is refused.
- Pre-op checklist. The case cannot start until the checklist is complete and a signed consent form is on file.
- Team, anaesthetic events, recovery observations, complications from a fixed list, cancellation reasons from a fixed list.
- Sign-off by surgeon and anaesthetist. They must be two different people.
- Theatre stock in batches with expiry, recorded against a case in theatre. Post-op bed can be chosen at completion.

**Billing**
- Charges start provisional and must be approved. Reversals are new negative charges; the original stays.
- Payments in cash or M-Pesa, allocated across charges oldest first. Receipts are numbered.
- Discounts by the billing lead only, with a reason.
- Refunds need three people: the officer requests, the billing lead approves, and a third person confirms the payout.
- Each priced record (medicine, test, panel, scan, surgery, bed type, delivery, consultation fee) holds its own price. Every price change is kept in its history with who and why. Printable PDF bill per visit.
- Charts: aged debtors, revenue collected by service, daily collections, refunds.
- Unpaid-charge alert every hour to on-duty nurses and reception for admitted patients.
- Currency is KES. No VAT.

**Clocking**
- Shifts by location, with a 15-hour cap (auto-close and alert) and a 9-hour rest rule.
- Capacity flags. The board shows present against maximum for each location.
- Overtime above a standard 8-hour shift (editable in the rules editor), with an admin CSV.
- Legacy duty URLs redirect to clocking.

**Administration hub**
- Top tasks: approve staff, change prices, manage wards and beds, browser approvals.
- Pending decisions across patient changes, refunds, stock adjustments and name corrections.
- System health: database size, last backup, scheduler status.
- Search across patients and staff. Configuration changelog.
- The rules editor is for superusers only. The data manager (Administration → Data manager) is for admins and superusers: it adds and corrects catalogue records and browses the rest. It never deletes anything, and every change is audited.

**Dashboards and audit**
- Charts per module, declared in `rules/rules.py` and laid out on the admin dashboard. Every feature model has a chart.
- Audit trail is append-only, with checksums.
- Clinical and audit records are read-only in the data manager. Catalogues are editable there. The Django admin at `/admin/` is for developers only: nothing in the app links to it.

## Quick start with Docker

This runs the app and a PostgreSQL database on one machine. It needs Docker Engine 24+ (or Docker Desktop) with the Compose plugin.

```bash
git clone <repo-url> hcms && cd hcms
cp .env.example .env
```

Edit `.env` and replace every value marked CHANGE ME. At minimum set:

- `DJANGO_SECRET_KEY`: generate with `python -c "import secrets; print(secrets.token_urlsafe(50))"`
- `DB_PASSWORD`: any strong password for the local database
- `DB_NAME`: use `hcms` for the Compose database (not `hospital_cms`)
- `DB_USER`: `hcms`
- `DB_HOST`: `db`
- `HCMS_FIELD_KEY`: generate with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
- `DJANGO_DEBUG=1` and `DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1` for a local run only

Then start the database and the app:

```bash
docker compose --profile local-db up -d --build
docker compose exec web python manage.py migrate
docker compose exec web python manage.py createsuperuser
```

Open http://127.0.0.1:8000 and sign in with the superuser's email. Sign-in sends a one-time code by email, so configure the mail settings in the app before anyone other than you needs to sign in.

Useful commands:

| Task | Command |
| --- | --- |
| See logs | `docker compose logs -f web` |
| Stop everything | `docker compose down` (keeps the data volumes) |
| Stop and delete all data | `docker compose down -v`. This deletes the database, consent files and backups. |
| Run a shell | `docker compose exec web python manage.py shell` |
| Run migrations | `docker compose exec web python manage.py migrate` |
| Fill test catalogues | `docker compose exec web python manage.py seed_catalogues` (needs `DJANGO_DEBUG=1`) |
| Make a backup now | `docker compose exec web python manage.py dbbackup --clean` |

The image does not contain the database, `.env`, consent PDFs or backups. Those live on volumes or on the database server, so rebuilding the image never loses data.

## Deploying the image

For a live hospital, the database should not run in the same container host as the app. Use a separate droplet (or managed PostgreSQL) for the database and run only the `web` service on the app host.

1. **Database server.** Install PostgreSQL 16 on its own host. Create a database and a user with a strong password, and allow connections only from the app host's private address. Enable backups (see [Backups and restore](#backups-and-restore)).
2. **App host.** Install Docker. Copy the repo (or only `Dockerfile`, `docker-compose.yml`, `.dockerignore`, the source and `.env`) to the host.
3. **`.env` for production.** Set `DJANGO_DEBUG=0`, a unique `DJANGO_SECRET_KEY`, the licence public key `HCMS_LICENCE_PUBLIC_KEY` (see [Licence](#licence); without it the licence is not enforced), `DB_HOST` to the database server's private address, `DB_PORT=5432`, your live domain in `DJANGO_ALLOWED_HOSTS` and `DJANGO_CSRF_TRUSTED_ORIGINS` (with `https://`), and the secure-cookie and HTTPS settings in the [configuration reference](#configuration-reference). Keep `.env` out of git and restrict it to `chmod 600`.
4. **Start the app.** Only the `web` service runs on this host. Start it without the local database profile:

   ```bash
   docker compose up -d --build web
   docker compose exec web python manage.py migrate
   docker compose exec web python manage.py createsuperuser
   ```

   `migrate` is a separate step on purpose. Run it once per release, after taking a backup, and read the migration output before moving on.
5. **HTTPS.** The container serves plain HTTP on port 8000. Put a TLS-terminating reverse proxy in front of it (Nginx, Caddy or a load balancer). The proxy must set `X-Forwarded-Proto` and `X-Forwarded-For`, and `HCMS_TRUST_PROXY=1` must be set only when that is true. Otherwise any client can fake its address for browser approval and rate limits.
6. **Check it works.** Sign in, open `/administration/`, and confirm that system health shows the database and the last backup.

To upgrade: take a backup, pull the new code, `docker compose up -d --build web`, then `docker compose exec web python manage.py migrate`.

Named volumes used by the Compose file:

| Volume | Holds | Lost if removed? |
| --- | --- | --- |
| `consent_files` | Signed surgical consent PDFs (mounted at `/app/private_media`) | Yes. Back it up. |
| `backups` | Local database dumps (mounted at `/app/data_backups`) | Yes. Copy them off the host. |
| `pgdata` | Local database (only with `--profile local-db`) | Yes. |

## Local setup without Docker

Requirements: Python 3.13 (3.12+ should work), PostgreSQL 14+, and `pg_dump` and `psql` on the PATH for backups and restores.

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                 # then fill in the database and secret settings
createdb hcms                        # or create it in pgAdmin
python manage.py migrate
python manage.py createsuperuser     # the first superuser, by email
python manage.py runserver
```

- `.env` must set `DB_NAME`. The legacy database name `hospital_cms` is refused on purpose.
- `HCMS_FIELD_KEY` is needed for encrypted fields (national ID, IP addresses). Without it, those fields are not stored.
- The SMTP password lives in `.env` only.
- Legacy `.env` files and database backups must never be copied into this project. Rotate any secret that was in the legacy `.env`.

## Configuration reference

Every setting is read from `.env` (or the process environment). Names and defaults come from `hospital_system/settings.py`.

**Django**

| Variable | Default | Meaning |
| --- | --- | --- |
| `DJANGO_SECRET_KEY` | none | Required. Unique and never reused. |
| `DJANGO_DEBUG` | `0` | `1` only on a development machine. Never on a server real users reach. |
| `ALLOW_STAFF_REGISTRATION` | `0` | Allows staff self-registration at all. The registration section of `rules/rules.py` still decides whether the form is open. |
| `DJANGO_ALLOWED_HOSTS` | empty | Comma-separated hostnames Django serves. |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | empty | Comma-separated `https://` origins users reach the app through. |

**HTTPS and cookies**

| Variable | Local HTTP | Behind HTTPS |
| --- | --- | --- |
| `DJANGO_SECURE_SSL_REDIRECT` | `0` | `1` |
| `DJANGO_SESSION_COOKIE_SECURE` | `0` | `1` |
| `DJANGO_CSRF_COOKIE_SECURE` | `0` | `1` |
| `DJANGO_SECURE_HSTS_SECONDS` | `0` | `3600` to start, then `31536000` |
| `DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS` | `0` | `1` only if every subdomain serves HTTPS |
| `DJANGO_SECURE_HSTS_PRELOAD` | `0` | `1` only if you intend to submit to the browser preload list |
| `HCMS_TRUST_PROXY` | `0` | `1` only behind a proxy that sets `X-Forwarded-For` |

**Database**

| Variable | Meaning |
| --- | --- |
| `DB_NAME`, `DB_USER`, `DB_PASSWORD` | Database name, user and password. `hospital_cms` is refused. |
| `DB_HOST`, `DB_PORT` | Database address. `db` for the Compose service, a private IP or hostname on a separate server, port `5432`. |
| `DBBACKUP_HOSTNAME` | Name written into backup file names. |

**Licence**

| Variable | Meaning |
| --- | --- |
| `HCMS_LICENCE_PUBLIC_KEY` | The vendor's Ed25519 public key, base64. Setting it turns licence enforcement on. Leave it unset only on a development machine. |

**Encryption, mail and scheduler**

| Variable | Meaning |
| --- | --- |
| `HCMS_FIELD_KEY` | Fernet key for encrypted fields and the saved mail password. Losing it means the saved mail password must be entered again, and encrypted fields cannot be read. Keep a copy somewhere safe. |
| `SCHEDULER_ENABLED` | `1` runs scheduled jobs in this process. Keep it on for exactly one process. Set `0` on any extra worker. |

Sign-in mail is configured in the app under the email settings page. The SMTP account password is encrypted with `HCMS_FIELD_KEY`. Without that key, mail falls back to the console.

## Licence

Each hospital runs its own install. A signed licence key sets how long the system stays fully usable.

**What a licence holds:** the hospital name, the expiry date, the maximum number of active users, and the enabled modules. The key is signed with the vendor's private key. Each install checks the signature offline.

**What happens over time:**

| Period | State | What staff can do |
| --- | --- | --- |
| Until 7 days before expiry | Active | Everything. |
| Last 7 days before expiry | Active, with a warning | Everything. Admins see a banner with the days left. |
| Expiry day to 3 days after | Grace | Everything. The banner says the licence has expired. |
| More than 3 days after expiry | Read-only | View records. Saving, billing, discharge, printing and export are refused. |
| No key installed, or the installed key fails its check | Locked | Every page shows a message. Only sign-in, sign-out and the licence page open. |

**Installing a key.** The superuser opens `/licence/`, pastes the key and submits. A key that fails its check is refused and nothing is saved. Every key ever installed is kept, and the history is read-only in admin.

**Vendor tools.** Run these on your own machine, never on a hospital install:

```bash
# Once: create the signing key. It is stored automatically outside the project:
#   Linux:   ~/.config/hcms/licence/hcms-signing.pem  (or $XDG_CONFIG_HOME/hcms/licence/)
#   macOS:   ~/Library/Application Support/hcms/licence/hcms-signing.pem
#   Windows: %APPDATA%\hcms\licence\hcms-signing.pem
python manage.py licence_keygen
# Prints HCMS_LICENCE_PUBLIC_KEY=... Put that value in every install's .env.

# For each hospital and renewal: print a key to paste into /licence/.
# The signing key is found automatically; there is no path option.
python manage.py issue_licence \
    --hospital "Kirinyaga Hospital" --expires 2027-12-31 --max-users 40 --modules wards,lab
```

Back up the key file. If it is lost, no new keys can be issued that existing installs accept. If it leaks, anyone can issue licences, so keep the key folder private and back up the file somewhere secure.

**Not enforced yet:** the maximum number of users, the enabled modules, and the emergency exemption for admitted patients in read-only mode (read-only currently refuses their care too). The lock runs inside the app, so a person with the code could edit it out. The design is in `docs/licence.md`.

## First run: accounts and test data

- **Superuser.** `python manage.py createsuperuser` (or `docker compose exec web python manage.py createsuperuser`). Superusers can open every screen, including the rules editor.
- **Reference data.** `python manage.py seed_reference` creates the departments and an example site with locations. It is safe to run more than once.
- **Test patients.** `python manage.py seed_patients --count 50` registers test patients through the normal registration service, so hospital numbers, consent for minors and duplicate checks behave as they do for reception. Use `--seed` for a different mix and `--user` to register as a specific account.
- **Test catalogues.** `python manage.py seed_catalogues` fills medicines, laboratory tests, imaging, surgical procedures, bed types, wards with beds, and theatres. Prices are recorded through the billing helper, so each one has history. It refuses to run unless `DJANGO_DEBUG=1`, and running it twice adds nothing new.
- **Test data is not live data.** Never run any of these commands against a hospital database.

## Backups and restore

- **Scheduled backup.** A daily job runs `dbbackup --clean` and keeps the newest `backup_keep` copies (see `rules/rules.py`, `SCHEDULE`). A failure creates an alert for superusers that links to the administration hub.
- **Manual backup.** `python manage.py dbbackup --clean`.
- **Restore.** `python manage.py dbrestore -I /absolute/path/to/backup.psql` (the path must be absolute). Restore only into an empty or throwaway database, and only after reading `docs/operations.md`.
- **Rehearse restores.** A backup you have not restored is not a backup. Restore into a scratch database regularly and compare a few row counts.
- **Where backups go.** `data_backups/` locally, or the `backups` volume in Docker. Copy them off the host.

## Scheduler

- Runs inside Django with APScheduler. No external cron.
- Starts from `CoreConfig.ready()` after a short delay. `SCHEDULER_ENABLED=0` turns it off, for management commands and tests.
- A PostgreSQL advisory lock (key `746201001`) makes sure only one process runs the schedule.
- Jobs: overdue-shift closing (every 5 minutes), long-wait alerts, bed-day posting, radiology unreported alerts (every 15 minutes), unpaid-charge alerts (hourly), registration window check, shift and pending-request digests, daily database backup, weekly job-log cleanup.
- Times, intervals and retention live in `rules/rules.py` under `SCHEDULE`. Each job also needs an entry in `core/scheduler.py` and `core/test_scheduler.py`.

## Rules

Capabilities, roles, schedules, limits and chart declarations live in `rules/rules.py`. Code reads them through `rules/__init__.py` only. The principle test fails if a role or capability name is written inline anywhere else. Use `Role.X` and `Cap.X`. The rules editor (superusers) changes the editable sections and records each change in the audit log.

## Tests

```bash
python manage.py test --parallel 1 --keepdb
python manage.py makemigrations --check --dry-run
```

- The full suite takes about seven to eleven minutes. Run it in the background if your tool times out (`nohup python manage.py test --parallel 1 --keepdb > test.log 2>&1 &`), then read the end of `test.log`.
- `--keepdb` reuses the test database between runs. Run the suite once without `--keepdb` to rebuild it from the migrations.
- The principle test (`tests/test_principles.py`) and the registration check (`tests/test_admin_registration.py`) enforce the rules in `CLAUDE.md`. A failure there is a design problem, not a test to skip.
- Browser checks are not automated. Automated tests cover services and page logic only.

## Repository layout

| Path | Contents |
| --- | --- |
| `hospital_system/` | Project settings, URLs, navigation, admin helpers. |
| `rules/` | Roles, capabilities, schedules, limits and chart declarations. |
| `core/` | Audit log, scheduler, email settings, shared helpers, management commands. |
| `access/`, `staff/`, `clocking/` | Sign-in, staff, shifts and locations. |
| `patients/`, `triage/`, `doctors_portal/`, `nursing/` | Registry, queue, consultation and nursing. |
| `lab/`, `radiology/`, `pharmacy/` | Diagnostics and medicines. Each has its own payment and second-person gates. |
| `wards/`, `surgery/`, `maternity/` | Beds and admission, theatre, and specialist flows. |
| `billing/`, `claims/` | Charges, payments, refunds and prices. |
| `licence/` | Licence keys, the read-only and lock states, and the install page. |
| `dashboards/`, `administration/` | Charts and the administration hub with the data manager. |
| `templates/`, `static/` | Shared templates and static assets. |
| `docs/` | TODO, progress log, parity matrix, operations notes. |
| `tests/` | Cross-module tests. Each app also has its own tests. |

## Troubleshooting and debugging

**The app will not start.**
- `docker compose logs web` shows the first error. A `DJANGO_SECRET_KEY` error means it is missing from `.env`.
- `django.db.utils.OperationalError: connection refused` means PostgreSQL is not reachable at `DB_HOST:DB_PORT`. Check the database is running, and from the app host run `pg_isready -h <DB_HOST> -p <DB_PORT>`.
- `password authentication failed` means `DB_USER` or `DB_PASSWORD` does not match the database.

**Sign-in code never arrives.**
- In development, the code is written to the console when mail is not configured. Check `docker compose logs web`.
- Check the mail settings page. If `HCMS_FIELD_KEY` changed, the saved mail password cannot be read and must be entered again.

**`DisallowedHost` or CSRF errors.**
- Add the host to `DJANGO_ALLOWED_HOSTS` and the full `https://` origin to `DJANGO_CSRF_TRUSTED_ORIGINS`, then restart the container.
- Behind a proxy, `HCMS_TRUST_PROXY` must be `1` only if the proxy sets the forwarded headers.

**Static files are missing or unstyled.**
- Rebuild the image so `collectstatic` runs again: `docker compose up -d --build web`.
- Without Docker, run `python manage.py collectstatic --noinput`.

**A page returns 403 or redirects unexpectedly.**
- Access is decided by capabilities, not by menu visibility. Check the user's role in the staff record and the capability in `rules/rules.py`.
- A card on the administration hub is shown only when its page will open for that user.

**Migrations.**
- `python manage.py makemigrations --check --dry-run` must report no changes before a release.
- If it reports changes, a model changed without a migration. Generate the migration and review it before committing.

**Scheduled jobs do nothing.**
- Only one process may run the scheduler, and it must have `SCHEDULER_ENABLED=1`. Check system health on the administration hub.
- Check the container or process logs for job errors, and the system health panel on the administration hub.

**Test failures after a stopped database.**
- "connection refused" during tests means PostgreSQL stopped. Start it and rerun the suite.

**Reading the audit trail.**
- `python manage.py verify_audit` checks the audit chain. Run it after any suspected tampering or restore.


## Not in this version
- Insurance claims. The claims app is kept as it was and has no new work.
- ICD-10 coding. It needs the WHO list, which is not in the project.
- Patient-facing results and any patient portal.
- Browser-tested screens. Automated tests cover services and page logic only.

## Known limitations

The full, owned list of open work is in `docs/TODO.md`. The short list below is what a user of the system should know today.

- The drug-interaction table needs pharmacist review.
- The vaccine schedule needs checking against the national programme.
- Pharmacy and lab label layouts have no automated tests.
- Radiology cancellation does not void a provisional charge. Billing does that.
- Theatre stock adjustments have no second-person approval.
- Partial national ID search is disabled by design.
- Merging patients links records but does not move visits or identifiers.
- Licence: the maximum number of users and the enabled modules are recorded in the key but not enforced yet.
- Licence: read-only mode refuses care for admitted patients too. The exemption must be added before go-live.
- Licence: the lock is a check inside the app. It stops a normal install, but a person with the code can remove it.
