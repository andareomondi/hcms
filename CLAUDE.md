# CLAUDE.md: notes for AI assistants working on HCMS

Read this before changing anything. It explains what the system is for, what state it is in, and the rules that protect patients and money.

## What we are building

HCMS is a hospital clinical management system: a Django modular monolith, one Django app per department, one PostgreSQL database, one permissions layer. The goal is a **state-of-the-art hospital management system that can be used in mainstream hospitals**, starting with a pilot in one department. Safety, auditability and correct money handling matter more than speed of delivery.

The codebase is `rebuild/combined`. It merges the legacy `hospital_cms` app (called "v1" in conversation; it lives on `main`) with the `hcms_rebuild` foundation (`rebuild/foundation`). The legacy screens and page flows are kept where both had a screen. The rebuild's rules, models, sign-in and tested code are kept as they were. `main` is the baseline for comparing behaviour, not the target.

## Current state (keep this section honest)

- Discharge is refused while the visit has open lab or imaging orders, open surgical cases, or prescriptions not yet dispensed or cancelled (`wards/services.py: _open_clinical_items`). Open nursing tasks are not checked, because the nursing module has no scheduled-dose model yet.
- Full suite: 480 tests, all passing, 1 skipped. Run with `python manage.py test --parallel 1 --keepdb`. It takes about 7 to 11 minutes, so run it in the background if your tool times out.
- Admission rules (100-character reason, only the assigned doctor, only during consultation) are enforced in `wards/services.py`. Do not reintroduce checks only in views.
- Payment gates use `billing.is_settled` (discharge) and `billing.may_release_care` (lab and imaging). Charges still `PROVISIONAL` count as unsettled.
- There is no shared price list. Each priced record holds its own `price`; consultation fees are `billing.ConsultationFee` rows. Price history is kept by simple-history (`history` on each record). Change prices with `billing.set_price`; a catalogue sets a first price with `billing.apply_price`.
- Admission opens a `WARD_STAY` encounter (`Admission.stay`). Bed-days and the discharge balance bill to it, and discharge closes it. The visit stays the clinical source (`Admission.encounter`). Reception cannot open a ward stay.
- Not built or not verified: ward orders during the stay (labs and scans ordered for a ward patient still run through a consultation), visit completion checks for pharmacy and nursing items, a decision on the emergency payment bypass, browser tests of the critical journeys. The full list is in `docs/TODO.md`.
- No screen has been checked in a real browser on the combined branch. Treat any UI claim as unverified until it has been seen.

## Rules that must not be broken

1. **Nothing clinical or financial is deleted.** Corrections are new rows that record who and why. Released results are amended, not overwritten. Payments are append-only.
2. **Every state change is audited.** Views and services call `log_action` with a named audit action.
3. **Permissions are capabilities.** Use `Role.X` and `Cap.X` from `rules/rules.py`. Never write a role or capability name as a string elsewhere; the principle test fails if you do. Templates only hide what the server already refuses.
4. **Money gates care.** Do not add a path that releases a medicine, sample, scan or bed without the gate. If a gate needs changing, change the gate in one place and test it.
5. **Second-person control.** Pharmacy checks are done by one pharmacist, by design (see the docstring in `pharmacy/services.py`). Lab results and radiology reports need a second person to verify only when the Settings flag `VERIFICATION` (`lab_second_verifier`, `radiology_second_verifier`) is on. It is off by default. The check is in `lab/services.py` and `radiology/services.py`, not in the views.
6. **Admission is a doctor's decision,** taken from an active consultation, with a reason of at least 100 characters.
7. **Never commit secrets or generated files.** `.env`, `private_media/` (consent PDFs written by test runs), `data_backups/` and `__pycache__` stay out of git. Do not copy legacy `.env` files into this project.
8. **Clinical content needs clinician sign-off.** The drug-interaction table, the vaccine schedule, vital-sign scales and any diagnosis codes must not be invented. Mark them as needing review and leave the decision to clinicians.

## How to work in this repo

- Use the project's own tools: `manage.py test`, `manage.py makemigrations --check --dry-run`, and the principle test in `tests/test_principles.py`.
- Write a failing test first for any bug, then fix it. Keep the test beside the module it covers.
- Tests that exercise a flow should go through the real services, not bypass them. Use `tests/helpers.py` (`staff_member`, `settle`, `LONG_ADMISSION_REASON`).
- Read `docs/parity-matrix.md` (what exists versus what is missing against the v1 plan) and `docs/progress-log.md` (what each increment built and what it left out) before starting a feature.
- Scheduled jobs need an entry in `rules/rules.py` (`SCHEDULE`), in `core/scheduler.py`, and in `core/test_scheduler.py`.
- Migrations: generate them, then run `makemigrations --check` to confirm none are missing.

## Branches and commits

- Work on a branch from `rebuild/combined`, commit, then fast-forward `rebuild/combined` once the suite passes. The owner has asked for pushes to `combined` after completed work.
- Commit messages describe the behaviour changed and why. End with the attribution lines the session asks for.
- Do not force-push. Do not rewrite shared history.

## Where to look

- `rules/rules.py`: roles, capabilities, schedules, limits, chart declarations.
- `hospital_system/navigation.py`: the sidebar and the page map.
- `triage/`: the queue and the encounter lifecycle.
- `doctors_portal/`: the consultation, orders, admission from a visit, and visit completion gates.
- `billing/`: charges, payments, approval, balances and the settled checks.
- `lab/`, `radiology/`, `pharmacy/`: diagnostics and medicines, each with its own gates.
- `wards/`: beds, admission, transfer, discharge and bed-day posting.
- `surgery/`, `maternity/`, `nursing/`: specialist flows.
- `access/`, `staff/`, `clocking/`: sign-in, staff, shifts.
- `core/`: audit, scheduler, email settings, shared helpers.
