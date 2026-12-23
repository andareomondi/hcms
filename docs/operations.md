# Operations: backup, restore, downtime, monitoring, deployment

Status of each item is tracked in `docs/TODO.md` (section F). This file holds the procedures and the evidence.

## 1. Backup and restore (F2): rehearsed

Rehearsed on the scratch database (`hcms_browser`, 116 tables, 76 migrations), not on a hospital server.

Procedure tested:

```
pg_dump -h <host> -U <user> -Fc -f hcms.dump <database>
createdb -h <host> -U <user> <new_database>
pg_restore -h <host> -U <user> -d <new_database> --no-owner hcms.dump
```

Results (scratch data, about 0.5 MB dump):

| Step | Time |
|---|---|
| Dump (`-Fc`) | about 0.13 s |
| Restore into an empty database | about 0.77 s |

After restore, row counts matched the source for every table compared: charges, payments, payment allocations, audit events, and all patient tables.

The daily job (`core/jobs.py: daily_db_backup`) uses Django `dbbackup`, so that path was rehearsed too:

```
DB_NAME=<source> manage.py dbbackup -q
DB_NAME=<target> manage.py dbrestore -I /absolute/path/to/file.psql.bin --noinput -q
```

- `dbbackup` took about 0.9 s; `dbrestore` about 1.3 s. Row counts matched.
- `dbrestore` takes its connection from settings. It does not accept `-U` or `-H`.
- `dbrestore -I` needs an absolute path. A bare filename is opened from the current folder, not from `data_backups/`, and fails.
- Filename quirk: the backup was labelled `default-hcms_test-...` although the dump header says `dbname: hcms_browser`. The content was correct, but the label is misleading. Not yet traced; the backup job should be checked before a pilot.

Not yet done:

- Timing on a production-size database. Scale these numbers before quoting a recovery time to a hospital.
- Restore onto a different server, and restore of real `data_backups/` copies written by the daily job on the hospital server.
- Tracing the filename label (see above).

## 2. Downtime procedure (F1): DRAFT, needs hospital sign-off

Nothing here has been reviewed by hospital staff. Every step must be confirmed by the pilot department before use.

When the system is offline, staff need to know:

- Who declares downtime, and how staff are told (to be decided by the hospital).
- Paper forms to use for registration, triage observations, orders, medicine dispensing and payments (to be designed with clinicians and billing).
- How paper records are back-filled into the system after recovery, and who checks them.
- How medicine and sample releases are authorised without the payment gate, and who records that (this interacts with the open emergency-bypass decision in TODO).
- How the audit trail covers the downtime period.

## 3. Monitoring (F3): checklist

Already present in the code:

- Scheduler job logs (see `core/scheduler.py`).
- Dashboard health block: database size, last backup, scheduler status (README).

Still missing:

- External alerting when the application or database is down.
- Alerting when the daily backup job fails (the failure is logged; nobody is notified).
- A log retention decision (the weekly job-log clean-up deletes old scheduler logs; the audit-log retention rule is not written down).

## 4. Deployment (F4): checklist

Before any hospital network deployment, confirm:

- [ ] Production settings: `DEBUG` off, a real `HCMS_FIELD_KEY` from the secret store, `SCHEDULER_ENABLED` set deliberately.
- [ ] TLS terminated in front of Django; secure session and CSRF cookies enabled.
- [ ] Database on a separate host, reachable only from the application network.
- [ ] Backups copied off the application server; restore rehearsed at production size.
- [ ] No `.env`, `private_media/` or `data_backups/` in the image or in git (see CLAUDE.md rule 7).
- [ ] `manage.py test` and `makemigrations --check` clean on the release commit.
- [ ] Site runbook written with the hospital network team (hardware, segmentation, who can reach the database).

## 5. Load and printers (F5, F7)

Not run. Load testing at registration and triage peak hours, and label and receipt printer tests, are still open. See `docs/TODO.md`.
