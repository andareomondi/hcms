# Feature parity matrix (v20)

Source: `Hospital_CMS_TODO_v1.md`. Status values follow the TODO: EXISTS & WORKS, EXISTS BUT INCOMPLETE,
EXISTS BUT BROKEN, MISSING, NOT APPLICABLE / OUT OF SCOPE. "Verify" means the code exists but has not been
exercised in a browser, so it is not claimed as working.

Scope decisions (user, v20): in scope now are pharmacy and laboratory first, then wards and admissions,
radiology, and maternity; insurance as internal claim records. Out of scope for now: blood bank, surgery and
theatre, specialty clinics.

v20 built in this increment: orders framework (doctor orders, billed as provisional service charges), and the
laboratory module (catalogue, collection, reception, versioned results, verification by a different person,
release, amendment, flags from configured limits only, consultation gate, worklist, dashboard charts).

## 0. Project-wide
| Item | Status | Action |
|---|---|---|
| Inventory, parity matrix, conventions | EXISTS BUT INCOMPLETE | This document. Conventions are in the README and tests. |
| Settings, dependencies, setup docs | EXISTS BUT INCOMPLETE | Verify production settings and backup docs in a later increment. |
| Duplicated responsibilities, circular imports | EXISTS & WORKS | Checked by test suite import of all apps; no cycles found in v20. |

## 1. Patient registry
| Item | Status | Action |
|---|---|---|
| Registration, hospital number, identifiers, DOB validation, consent for minors | EXISTS & WORKS | Keep. |
| Search across fields as you type, paginated registry | EXISTS & WORKS | Keep. |
| Duplicate detection and review (PossibleDuplicate) | EXISTS BUT INCOMPLETE | Merge is MISSING (1.2). |
| Safe patient merge | MISSING | Later increment with audit and history preservation. |
| Guardians, next-of-kin, guarantor, family, language, accessibility | MISSING | Later increment. |
| Unknown-identity emergency patients | EXISTS BUT INCOMPLETE | Verify in emergency flow. |
| Unified longitudinal record | EXISTS BUT INCOMPLETE | Print file exists (visits, triage, notes, released lab results). Diagnoses, medications, imaging, admissions, documents, referrals, immunisation MISSING. |
| Allergies | EXISTS BUT INCOMPLETE | Recorded by clinical roles with history rows. Unknown-versus-none status to verify. |
| Consent | EXISTS BUT INCOMPLETE | Recorded and checked for minors at triage. Withdrawal evidence and privacy notices to verify. |
| Patient documents | MISSING | Later increment. |

## 2. Encounters and patient flow
| Item | Status | Action |
|---|---|---|
| Encounter types incl. maternity | EXISTS BUT INCOMPLETE | Types exist; maternity workflow MISSING. |
| Encounter cancellation, transfer, reopen | MISSING | Later increment. |
| Queue states waiting / called / in consultation / completed | EXISTS & WORKS | Keep. |
| Waiting on diagnostics (returning patients) | EXISTS BUT INCOMPLETE | Lab gate blocks completion while results are open; queue state for "awaiting results" not yet shown on the board. |
| Queue reassignment with history | MISSING | Later increment. |

## 3. Triage and emergency
| Item | Status | Action |
|---|---|---|
| Vitals, priority, notes, append-only history | EXISTS & WORKS | Keep. |
| BMI, pain score, MUAC, height, danger signs, configurable scale | MISSING | Needs clinically approved scale from the hospital. |
| Emergency queue separation, resuscitation flag | EXISTS BUT INCOMPLETE | Priority only. |

## 4. Doctor workspace and consultation
| Item | Status | Action |
|---|---|---|
| Assigned patients, call next, resume, patient identity shown | EXISTS & WORKS | Keep. |
| Clinical notes, addenda, no silent edits | EXISTS & WORKS | Keep. |
| HPI, history, review of systems, differential, follow-up, drafts | MISSING | Later increment. |
| Structured diagnoses (primary/secondary, provisional/confirmed) | MISSING | Needs code system decision; no codes invented. |
| Orders framework | EXISTS BUT INCOMPLETE (v20) | Built for laboratory. Medication, imaging, procedure, referral, admission, follow-up orders MISSING. Cancellation and duplicate warnings MISSING. |
| Completion criteria | EXISTS BUT INCOMPLETE | Requires a note and no open lab orders. Exception path, reopen, summary MISSING. |

## 5. Pharmacy (built in v21)
| Item | Status | Action |
|---|---|---|
| Medicine catalogue: generic, brand, strength, form, route, unit, controlled flag, reorder level, active flag, price link | EXISTS & WORKS (v21) | Formulary and price history use the billing price list. Barcode, suppliers and item mapping MISSING. |
| Prescription: dose, frequency, duration, quantity, instructions, prescriber, linked to encounter | EXISTS & WORKS (v21) | Written by a doctor in consultation. Cancel allowed only with nothing dispensed. Drafts, signing, amendments, refills, external medicines MISSING. |
| Dispensing: FEFO batch choice, partial dispensing, remaining quantity, row-locked, billed provisional | EXISTS & WORKS (v21) | Substitution reason, labels/receipts, interaction and duplicate alerts MISSING. |
| Stock by batch, expiry, receipts, adjustments, write-offs, movement ledger, negative stock refused | EXISTS & WORKS (v21) | Stock is stored location-free (single store). Transfers, returns, stock counts, purchase orders, valuation MISSING. |
| Medication administration (MAR) | MISSING | Needs wards and nursing. Dispensing is recorded as dispensing, not administration. |
| Pharmacy dashboard | EXISTS BUT INCOMPLETE (v21) | Charts for forms, prescription status, dispensing per day, expiry, stock movements. Low-stock and expiry lists are on the stock page. |

## 6. Laboratory
| Item | Status | Action |
|---|---|---|
| Test catalogue with units, specimen, reference and critical limits, price, active flag | EXISTS & WORKS (v20) | Limits are entered by hospital staff; none are invented. Panels, TAT target, categories MISSING. |
| Orders linked to patient, encounter, ordering clinician; billing | EXISTS & WORKS (v20) | Charge is provisional until billing approves. Priority and indication MISSING. |
| Collection and reception | EXISTS & WORKS (v20) | Specimen identifier, rejection, recollection, multiple specimens MISSING. |
| Results: versions, verification by a different person, release, amendment | EXISTS & WORKS (v20) | Covered by tests. |
| Abnormal and critical flags from configured criteria | EXISTS & WORKS (v20) | Flags never change when limits change later. |
| Critical-result notification and acknowledgement | MISSING | Needs notifications work (section 20). |
| Print or export of lab report | MISSING | Later increment. |
| Reagents, equipment, QC, TAT metrics | MISSING | Later increment. |
| Lab dashboard | EXISTS BUT INCOMPLETE (v20) | Orders by status, orders per day, flags, active tests by specimen. Pending-verification and TAT figures MISSING. |

## 7. Radiology (built in v21)
| Item | Status | Action |
|---|---|---|
| Imaging catalogue: code, name, modality, body part, price, active | EXISTS & WORKS (v21) | Keep. |
| Imaging orders with indication, priority, body side, billed provisional | EXISTS & WORKS (v21) | Cancellation and duplicate warnings MISSING. |
| Arrival, study performed, report with findings and impression, critical flag | EXISTS & WORKS (v21) | Scheduling and modality worklists MISSING. |
| Report verification by a different radiologist, release, versioned amendment | EXISTS & WORKS (v21) | With a single radiologist on duty, verification is blocked by design. |
| Image upload, PACS/DICOM | MISSING | Planned integration. Not claimed. |
| Critical-finding notification and acknowledgement | MISSING | Needs notifications work (section 20). The flag is shown to the doctor only. |
| Imaging gate on consultation completion | EXISTS & WORKS (v21) | Open imaging blocks completion, same as lab. |
| Radiology dashboard | EXISTS BUT INCOMPLETE (v21) | Modality, status, per-day, critical flag. Turnaround and reports-pending figures MISSING. |

## 8. Wards and admissions (built in v21)
| Item | Status | Action |
|---|---|---|
| Wards and beds, labels per ward, isolation flag, configured by administrators | EXISTS & WORKS (v21) | Bed removal is not offered; beds are taken out of service. |
| Bed states: vacant, occupied, being cleaned, out of service, with reasons and a status log | EXISTS & WORKS (v21) | Reserved state MISSING. |
| Admission from consultation: vacant bed, type, reason, diagnosis, expected discharge | EXISTS & WORKS (v21) | Admission approval workflow MISSING. One active admission per patient and per bed, enforced by the database. |
| Transfer between beds with reason and history | EXISTS & WORKS (v21) | Handover notes MISSING. |
| Discharge: summary and destination required, bed to cleaning | EXISTS & WORKS (v21) | Discharge documents, medication reconciliation, financial clearance MISSING. |
| Bed-day and ward charges | EXISTS & WORKS (v22) | Daily flat rate per bed type, from the bed type's active price. Posted as provisional charges by the BEDDAY_POST action or the `post_bed_days` command; idempotent per day; discharge day not charged. No scheduler is wired, so it runs when someone posts it or the command is scheduled on the server. |
| Ward dashboard | EXISTS BUT INCOMPLETE (v21) | Occupancy by ward, bed states, admissions, transfers. Length-of-stay and discharge-pending figures MISSING. |
| Ward rounds, progress notes, care plans, handover | MISSING | Observations and MAR are in section 9. Ward rounds and care plans not built. |

## 9. Nursing
| Item | Status | Action |
|---|---|---|
| Observations: temperature, pulse, respiratory rate, blood pressure, SpO2, pain score, with plausibility bounds | EXISTS & WORKS (v22) | Bounds reject impossible entries only; no clinical alert thresholds are invented. |
| Overdue observation flag per admitted patient from the ward's observation interval | EXISTS & WORKS (v22) | Interval set per ward (1 to 24 hours). |
| Medicine administration record: given, refused, held, not available, with dispense and reason rules | EXISTS & WORKS (v22) | GIVEN requires a dispensed prescription and the dose. Other outcomes need a reason. Scheduled dose times MISSING. |
| Nursing census and patient view | EXISTS & WORKS (v22) | Nursing dashboard: observations per day, administrations by outcome. |
| Care plans, nursing notes, handover, pressure-area and fluid charts | MISSING | Not built. |

## 10. Maternity (built in v21)
| Item | Status | Action |
|---|---|---|
| Pregnancy record for a female patient: gravida, parity, LMP, due date as entered by the clinician, risk factors | EXISTS & WORKS (v21) | The due date is not calculated automatically; the clinician enters it. One active pregnancy per patient. |
| Antenatal visits with gestation, weight, blood pressure, notes | EXISTS & WORKS (v21) | Values are checked for plausibility only. No clinical thresholds are built in. |
| Delivery: time, type, outcome, attendant, complications; closes the pregnancy | EXISTS & WORKS (v21) | Labour observations and partograph MISSING. |
| Newborn records: birth order, temporary name, sex, weight, Apgar 1 and 5 | EXISTS & WORKS (v22) | Each newborn is registered as a full patient at birth, with the mother as the consenting guardian (MOTHER). Identity reconciliation after a name change MISSING. |
| Maternity dashboard | EXISTS BUT INCOMPLETE (v21) | Pregnancy status, ANC visits per month, deliveries by type, newborns by sex. Statutory reports MISSING. |
| Postnatal care, vaccinations, breastfeeding, maternal and newborn transfer | MISSING | Later phase. |

## 11. Surgery (built in v22), 17. Blood bank, 28. Specialty clinics
| Item | Status | Action |
|---|---|---|
| Theatres and surgical procedure catalogue with a linked price | EXISTS & WORKS (v22) | Procedures without an active price cannot be booked. |
| Booking from consultation: procedure, theatre, start, expected duration, priority, indication | EXISTS & WORKS (v22) | Theatre overlap and past start refused. Booked provisional charge. |
| Safety checklist: consent, identity, site marking, fasting, anaesthesia assessment | EXISTS & WORKS (v22) | Checklist items are recorded as ticked; the case becomes READY only when all are ticked. Starting requires READY. |
| Theatre record: procedure performed, anaesthesia, end time, recovery destination | EXISTS & WORKS (v22) | Completion requires the record. Visit completion is blocked while a case is open. |
| Cancel or postpone with a reason | EXISTS & WORKS (v22) | Stop action records the kind and reason. |
| Theatre list and surgery dashboard | EXISTS & WORKS (v22) | Cases by theatre, procedures booked, cases by status, cases per day, complications by flag. |
| Anaesthesia records, implants, surgical notes templates, post-operative orders | MISSING | Not built. |
| Blood bank; specialty clinics | NOT APPLICABLE / OUT OF SCOPE (user decision) | Unchanged. |

## 12–13. Appointments, referrals
| Item | Status | Action |
|---|---|---|
| Whole section | MISSING | Later phase. |

## 14. Billing
| Item | Status | Action |
|---|---|---|
| Price catalogue with history; provisional and approved charges; void and reversal | EXISTS & WORKS | Keep. |
| Payments with methods and payer details; receipts; refunds with limits | EXISTS & WORKS | Keep. |
| Service charges from clinical events (lab orders) | EXISTS & WORKS (v20) | Consultation and lab charges. Pharmacy and radiology charges MISSING. |
| Deposits, allocation, statements, discounts, credit, reconciliation | MISSING | Later increment. |
| Billing dashboard | EXISTS BUT INCOMPLETE | Charts exist; reconciliation tests against source rows to add. |

## 15. Insurance and claims
| Item | Status | Action |
|---|---|---|
| Internal SHA claim records: prepared from approved charges, submitted by hand, decided, rejected with reason, corrected | EXISTS & WORKS (v22) | Internal records only. HCMS does not connect to SHA, does not transmit claims and does not receive decisions. Decisions are entered by hand. Other schemes MISSING (SHA cases only, per user decision). |
| Claims dashboard: claims by status, claimed vs approved | EXISTS BUT INCOMPLETE (v22) | Covers decided claims only. |

## 16. Procurement, 18. Equipment
| Item | Status | Action |
|---|---|---|
| Whole section | MISSING | Later phase. |

## 19. Staff and clocking
| Item | Status | Action |
|---|---|---|
| Registration approval, roles, deactivation, clocking, shift limits, duty location | EXISTS & WORKS | Keep. |
| Rosters, leave, attendance corrections, swaps, licence expiry | MISSING | Later phase. |

## 20. Notifications
| Item | Status | Action |
|---|---|---|
| Shift, registration, account and security notifications | EXISTS BUT INCOMPLETE | Released results of other kinds are not notified. |
| Critical lab or imaging results: notify the ordering doctor, who acknowledges | EXISTS & WORKS (v22) | In-app notification. Acknowledgement is recorded with time and the notification is marked read. No SMS or email. |

## 21. Dashboards
| Item | Status | Action |
|---|---|---|
| Admin layout with triage, billing, laboratory, doctors, patient, staff charts | EXISTS BUT INCOMPLETE | Charts are database-backed. Pharmacy, radiology, ward, maternity dashboards MISSING. |

## 22. Access control and security
| Item | Status | Action |
|---|---|---|
| Capability-based permissions enforced in services and views; principle tests | EXISTS & WORKS | Keep. |
| MFA/OTP, break-glass, rate-limit, session revocation | EXISTS BUT INCOMPLETE | Verify each in the access app; not changed in v20. |

## 23. Audit
| Item | Status | Action |
|---|---|---|
| Actions logged for triage, billing, clinical notes, lab steps | EXISTS BUT INCOMPLETE | Previous and new values for material changes MISSING; print and export audit partial. |

## 24–27. Compliance, backup, reporting, integrations
| Item | Status | Action |
|---|---|---|
| Data-protection review, retention, breach procedure | MISSING | Needs qualified compliance input; documentation only. |
| Scheduled backups | EXISTS BUT INCOMPLETE | dbbackup app present; restore tests not run. |
| Public-health reports, interoperability, SHA, M-Pesa, eTIMS | MISSING | Planned only. Nothing is labelled as connected. |

## 29–30. UI and testing
| Item | Status | Action |
|---|---|---|
| Consistent layout, pagination, validation, empty states | EXISTS BUT INCOMPLETE | Browser checks have not been run for any version. |
| Automated tests | EXISTS & WORKS | 236 tests pass on PostgreSQL in v20 (1 skipped). |
| Browser and end-to-end tests | MISSING | Needed before any UI claim. |
