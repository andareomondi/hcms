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

Not yet done:

- Timing on a production-size database. Scale these numbers before quoting a recovery time to a hospital.
- The Django `dbbackup` / `dbrestore` commands. The rehearsal used `pg_dump` and `pg_restore` directly. The daily job (`core/jobs.py: daily_db_backup`) uses `dbbackup`, so its output format must be checked with a real restore before it is relied on.
- A restore onto a different server, and restore of `data_backups/` copies written by the daily job.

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
