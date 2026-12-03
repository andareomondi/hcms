# Progress log

## v20 (2026-12-02)
- Read the TODO and classified every section (see parity-matrix.md).
- Scope from user: pharmacy and laboratory first; then wards and admissions, radiology, maternity; insurance as internal claim records; blood bank, surgery and specialty clinics out of scope.
- Added the `lab` app: TestCatalogue, LabOrder, LabResult (versioned), services, views, templates, charts, tests.
- Added lab capabilities: LAB_ORDER (doctor), LAB_COLLECT (triage nurse, nurse), LAB_CATALOGUE (lab supervisor, admin). Existing LAB_RECEIVE, LAB_ENTER_RESULT, LAB_VERIFY, LAB_AMEND kept.
- Added billing.create_service_charge (provisional SERVICE charge per ordered test).
- Doctors portal: order a lab test during a consultation; completion blocked while any lab order is open; released results shown on the consultation.
- Navigation: Laboratory group. Dashboard: Laboratory group in the admin layout.
- Migrations: `lab/0001_initial`. `makemigrations --check` reports no changes.
- Tests: `python manage.py test --keepdb` on PostgreSQL: 236 run, OK, 1 skipped (previously 219 at v19, plus 17 lab tests).
- Not done: browser checks; pharmacy; radiology; wards; maternity; internal claims; critical-result notifications.
- Known limitation: the seeded starting prices remain placeholders until the hospital sets its tariff.

## v21 (2026-12-02)
- Added pharmacy: medicine catalogue, prescriptions from consultation, dispensing with first-expiry-first-out batches, row locks, provisional billing, stock batches and an append-only movement ledger, receipts, adjustments, write-offs, expiry and low-stock views.
- Added radiology: imaging catalogue, orders from consultation, arrival, performance, report with critical flag, verification by a different radiologist, release, versioned amendment, imaging gate on visit completion.
- Added wards and admissions: wards and beds, bed status log, admission from consultation, transfer with history, discharge requiring a summary, database constraints for one active admission per patient and per bed.
- Added maternity: pregnancy record for female patients, antenatal visits, delivery closing the pregnancy, newborn records.
- Capabilities added: PHARMACY_PRESCRIBE, PHARMACY_CATALOGUE, PHARMACY_STOCK, RADIOLOGY_ORDER, RADIOLOGY_PERFORM, RADIOLOGY_VERIFY, RADIOLOGY_CATALOGUE, WARD_CONFIGURE, BED_MANAGE, ADMISSION_TRANSFER, MATERNITY_RECORD.
- Billing: create_service_charge takes an optional total amount (for quantities).
- Dashboards: Pharmacy, Radiology, Wards, Maternity groups in the admin layout.
- Migrations: pharmacy, radiology, wards, maternity (0001_initial each). makemigrations --check: no changes.
- Tests: full suite on PostgreSQL: 274 run, OK, 1 skipped. New module tests: 38 (tests/test_clinical_modules.py).
- Not built: internal claim records; bed-day charges; nursing; MAR; radiology PACS and critical-result notification; newborn identity reconciliation; browser checks for every page.
- Decision to confirm: radiology verification needs two radiologists. A hospital with one radiologist must add a second verifier or change the rule.

## v22 (2026-12-02)
- Added surgery: theatres, procedure catalogue with prices, booking from consultation with overlap and past-start checks, safety checklist gating the start, theatre record required to complete, cancel and postpone with reason, surgery dashboard. Open surgical cases block visit completion.
- Added nursing: observations with plausibility bounds, overdue flag from ward interval, medicine administration record (GIVEN needs a dispense and dose), census and patient views, nursing dashboard.
- Added SHA claim records (internal only): prepared from approved visit charges, submitted by hand, decided (approved, partly approved, rejected with reason), corrected back to draft. One open claim per visit. No SHA connection.
- Bed-day charges: daily flat rate per bed type, posted idempotently, discharge day excluded. Bed type required to admit.
- Critical lab and imaging results notify the ordering doctor in-app; acknowledgement in the notification dropdown.
- Radiology: a single radiologist may verify their own report only with a stated reason; the report is marked self-verified.
- Newborns registered as full patients at birth with the mother as guardian.
- Migrations generated: notifications 0002, radiology 0002, wards 0002, maternity 0002, nursing 0001, surgery 0001, claims 0001. makemigrations --check: no changes.
- Tests: full suite on PostgreSQL: 297 run, OK, 1 skipped. New module tests/test_v22.py: 30 tests. Existing WardTests setUp updated for bed types.
- Fixed: admission lock query used FOR UPDATE on a nullable join (now of=self).
- Not built: labour and postnatal care; bed-day scheduler; care plans and nursing notes; anaesthesia records; blood bank and specialty clinics (out of scope); browser checks on any page.

## v23 (2026-12-02)
- Surgery: a case page (GET) that holds the checklist, start, theatre record and cancel or postpone controls. The consultation link opens it. Checklist, start, complete and stop now return to the case page.
- Bed-day scheduler: every run is recorded in the audit log (including runs that post nothing). The ward board shows the time of the last run. Setup is in docs/scheduling.md (a daily cron entry for `post_bed_days`).
- Browser check (headless Chromium, scratch database, scratch settings with browser authorisation turned off for the check only): admin, nurse and billing pages for the new features load without server errors or console errors. The nurse completes checklist, start and theatre record on a surgical case.
- Tests: full suite 300 run, OK, 1 skipped (tests/test_v22.py now 32 tests).
- Not built: labour and postnatal care; anaesthesia records; care plans and nursing notes; the scheduler itself is cron on the server, not inside HCMS; blood bank and specialty clinics (out of scope).
