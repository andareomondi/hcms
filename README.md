# HCMS Combined

Hospital clinical management system. This project merges the legacy `hospital_cms` app with the `hcms_rebuild` foundation. Where both had a screen, the legacy screen and its page flow are kept. The rebuild's rules, models, sign-in and tested code are kept as they were.

## Status, goals and where to start

- **Goal:** a state-of-the-art hospital management system that mainstream hospitals can use, starting with a pilot in one department. Safety, audit and correct money handling come before speed.
- **Status:** the full suite passes (475 tests, 1 skipped). Several flows are still incomplete, and no screen has been checked in a real browser on this branch. The gaps are listed in `docs/TODO.md`.
- **Working notes for developers and AI assistants:** `CLAUDE.md` holds the rules that must not be broken, the current state, and how to work in this repo.
- **Build history:** `docs/progress-log.md` (what each increment built and left out) and `docs/parity-matrix.md` (what exists against the v1 plan).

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
- The rules editor and the Django data manager are for superusers only.

**Dashboards and audit**
- Charts per module, declared in `rules/rules.py` and laid out on the admin dashboard. Every feature model has a chart.
- Audit trail is append-only, with checksums.
- Clinical and audit records are read-only in the Django admin. Catalogues are editable.

## Not in this version
- Insurance claims. The claims app is kept as it was and has no new work.
- ICD-10 coding. It needs the WHO list, which is not in the project.
- Patient-facing results and any patient portal.
- Browser-tested screens. Automated tests cover services and page logic only.

## Rules

Capabilities, roles, schedules, limits and chart declarations live in `rules/rules.py`. Code reads them through `rules/__init__.py` only. The principle test fails if a role or capability name is written inline anywhere else. Use `Role.X` and `Cap.X`.

## Setup

Requirements: Python 3.13 (or 3.12+), PostgreSQL 14+, and `pg_dump` on the PATH for backups.

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                 # then fill in the database and secret settings
createdb hcms_combined               # or create it in pgAdmin
python manage.py migrate
python manage.py createsuperuser     # the first superuser, by email
python manage.py runserver
```

- `.env` must set `DB_NAME`. The legacy database name `hospital_cms` is refused on purpose.
- `HCMS_FIELD_KEY` is needed for encrypted fields (national ID, IP addresses). Without it, those fields are not stored.
- The SMTP password lives in `.env` only.
- Legacy `.env` files and database backups must never be copied into this project. Rotate any secret that was in the legacy `.env`.

## Scheduler

- Runs inside Django with APScheduler. No external cron.
- Starts from `CoreConfig.ready()` after a short delay. `SCHEDULER_ENABLED=false` turns it off, for management commands and tests.
- A PostgreSQL advisory lock (key `746201001`) makes sure only one process runs the schedule.
- Jobs: overdue-shift closing (every 5 minutes), long-wait alerts, bed-day posting, radiology unreported alerts (every 15 minutes), unpaid-charge alerts (hourly), registration window check, shift and pending-request digests, daily database backup, weekly job-log cleanup.
- Times, intervals and retention live in `rules/rules.py` under `SCHEDULE`. Each job also needs an entry in `core/scheduler.py` and `core/test_scheduler.py`.
- Backups go to `data_backups/`. The newest `backup_keep` copies are kept.

## Tests

```bash
python manage.py test --noinput
python manage.py makemigrations --check --dry-run
```

The full suite takes about seven to eleven minutes. Run it in the background if your tool times out. A stopped PostgreSQL shows as "connection refused"; start it and rerun.

## Known limitations

The full, owned list of open work is in `docs/TODO.md`. The short list below is what a user of the system should know today.

- The drug-interaction table needs pharmacist review.
- The vaccine schedule needs checking against the national programme.
- Pharmacy and lab label layouts have no automated tests.
- Radiology cancellation does not void a provisional charge. Billing does that.
- Theatre stock adjustments have no second-person approval.
- Partial national ID search is disabled by design.
- Merging patients links records but does not move visits or identifiers.
