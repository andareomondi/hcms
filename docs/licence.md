# Licence

HCMS runs as one install per hospital, each with its own database. A licence is a key signed by the
vendor. The install checks it offline. Expiry restricts the system in stages.

## Decisions

| Topic | Decision |
|---|---|
| Deployment | One install per hospital, own database. No shared tenancy. |
| Scope | Whole system. Not per module. |
| Key | Ed25519 signature made by the vendor's private key. Installed by a superuser. |
| Key contents | Hospital name, expiry date (YYYY-MM-DD), maximum active users, enabled modules. |
| Grace period | 3 days after expiry with full use. |
| After grace | Read-only: no create, change, bill, discharge or save. Viewing is allowed. |
| Printing and export | Off in read-only. |
| Care in read-only | Only patients already admitted keep their care. No new emergency visits. |
| Warnings | Banner for admins from 7 days before expiry. |
| Management | Superuser only. Renewals extend from the current expiry date. |
| Tamper or missing licence | Full lock. Every page shows a message. Only sign-in, sign-out and the licence page stay open. |

## Token format

    v1.<base64url(JSON payload)>.<base64url(Ed25519 signature over the payload part)>

Payload fields: `hospital`, `expires` (YYYY-MM-DD), `max_users`, `modules` (list), `issued` (YYYY-MM-DD),
`id` (UUID).

## States

- `ACTIVE`: today is on or before the expiry date.
- `GRACE`: after expiry, within 3 days. Full use.
- `READ_ONLY`: more than 3 days after expiry. Views only.
- `LOCKED`: no licence installed, or the signature or payload failed to verify.

## Enforcement

`licence.middleware.LicenceMiddleware` applies the state to every request. Public paths stay open:
static files, sign-in and sign-out, the one-time code screen, and the licence page. The licence page
itself is superuser-only.

Enforcement runs only when the install has a licence public key (`HCMS_LICENCE_PUBLIC_KEY`). A
production deployment must set it. Without it, enforcement is off and the admin page shows a warning.

## Tools

- `manage.py licence_keygen`: creates the signing key in the key folder outside the project and prints the public
  key for `HCMS_LICENCE_PUBLIC_KEY`. It refuses to overwrite an existing key. The folder is:
  Linux `$XDG_CONFIG_HOME/hcms/licence/` (default `~/.config/hcms/licence/`), macOS
  `~/Library/Application Support/hcms/licence/`, Windows `%APPDATA%\hcms\licence\`.
- `manage.py issue_licence --hospital ... --expires YYYY-MM-DD --max-users N --modules a,b`: reads the key from
  the same folder and prints a token to install. `--modules` is optional.

## Not in this increment

- Enforcing `max_users` when staff accounts are activated.
- Enforcing enabled modules.
- An emergency exemption for admitted patients inside read-only mode. Read-only currently blocks every
  write, including care for admitted patients. This must be added before go-live.
- An online check against a vendor server.
