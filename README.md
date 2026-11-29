# HCMS Rebuild: Foundation v2

Staff side of the rebuilt Hospital Clinical Management System. The patient module is a placeholder until its design is decided.

## What is in v2
- Email-based staff sign-in with an email one-time code (OTP) as the second factor.
- Registration with approval, role assignment, employee IDs and an approval queue.
- Clocking in and out: shifts, locations, capacity flags, moves, a 15-hour cap and 9-hour rest.
- Personal and admin dashboards with charts, a role guide, a read-only rules page and the audit log.
- Scheduled jobs (APScheduler): overdue-shift closing, registration window, daily summaries, pending-request digest, daily database backup and weekly job-log cleanup.
- All rules live in `rules/rules.py`. Code reads them through `rules/__init__.py` only.

## Not ported in v2
- The access app and browser authorisation (`hcms_proof.js`, `/access/challenge/`, `/access/proof/`). The sign-in pages no longer load it and the "Trusted device" pill is hidden until that flow is rebuilt.
- The legacy duty module pages and the other legacy modules.
- The patient module (placeholder only).

## Setup

Requirements: Python 3.13 (or 3.12+), PostgreSQL 14+, and `pg_dump` on the PATH for backups.

```bash
python -m venv venv                  # create the venv inside the project folder
source venv/bin/activate             # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                 # then fill in the database settings
createdb hcms_rebuild                # or create it in pgAdmin
python manage.py migrate
python manage.py createsuperuser     # the first superuser, by email
python manage.py runserver
```

`.env` must set `DB_NAME` to a new database name (default `hcms_rebuild`). The legacy name `hospital_cms` is refused on purpose.

## Scheduler
- Jobs start from `CoreConfig.ready()` after a short delay, under `runserver`, gunicorn or uvicorn.
- `SCHEDULER_ENABLED=false` in `.env` turns the scheduler off (for example for management commands or tests).
- A PostgreSQL advisory lock (key `746201001`) makes sure only one worker runs the schedule, even with several gunicorn workers.
- Schedule times and retention live in `rules/rules.py` under `SCHEDULE`.
- Backups are written to `data_backups/` and the newest `backup_keep` copies are kept.

## Tests
```bash
python manage.py test
```
`tests/test_principles.py` fails if a role name, capability or rule value is written outside `rules/`.

## Decision documents
- `hcms-rebuild-staff-decisions.md`
- `hcms-rebuild-login-and-clocking-decisions.md`
