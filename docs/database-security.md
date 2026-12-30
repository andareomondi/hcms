# Database security runbook (PostgreSQL 16)

This runbook is for the hospital's database server. It cannot be applied from the development sandbox, because pgaudit is not installed there. Run each step on the server and record the date.

## 1. Network and login

- Allow connections to PostgreSQL only from the application server (firewall, and `listen_addresses` set to that interface).
- In `pg_hba.conf`, use `scram-sha-256` for every host line and remove `trust` lines. Do not allow `local all postgres peer` for application users.
- Give the application its own role with no superuser rights and no `CREATEDB`:
  `CREATE ROLE hcms_app LOGIN PASSWORD '...'; GRANT CONNECT ON DATABASE hcms TO hcms_app;`
  Grant only the schema privileges the app needs. Keep migrations on a separate, higher-privileged role that is not used by the web process.

## 2. Install pgaudit

```
sudo apt install postgresql-16-pgaudit
```

In `postgresql.conf`:

```
shared_preload_libraries = 'pgaudit'
pgaudit.log = 'ddl, role, write'      # add 'read' only if the hospital needs read logging (it is verbose)
pgaudit.log_parameter = off            # keeps patient values out of the log
pgaudit.log_relation = on
```

Restart PostgreSQL (`sudo systemctl restart postgresql@16-main`), then in the database:

```
CREATE EXTENSION pgaudit;
ALTER ROLE hcms_app SET pgaudit.log = 'write';
```

Check it: run an UPDATE as `hcms_app` and confirm a `AUDIT:` line in the server log.

## 3. Logs

- Logs can still contain patient identifiers, so restrict the log folder to the database service user (mode 0700).
- Ship logs to a store the application cannot write to, and keep them for the hospital's retention period.
- Rotate logs (`logrotate`) and review them with the data protection officer.

## 4. Verify

- `SELECT * FROM pg_extension WHERE extname = 'pgaudit';` returns one row.
- `SHOW shared_preload_libraries;` includes `pgaudit`.
- Confirm the app role cannot drop tables or read `pg_authid`.

## Limits of this runbook

Field encryption (`core/field_crypto.py`) protects only the fields it covers. Full-disk encryption and TLS between the app and the database are still needed.
