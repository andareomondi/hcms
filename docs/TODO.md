# HCMS TODO: what stands between this build and a mainstream hospital

Status values: **OPEN** (not started), **DECISION** (needs a call from the hospital or the owner before work),
**IN PROGRESS**, **DONE**. Items 1 and 2 of the review (ward-stay handoff and discharge/completion checks, and the
browser test of critical journeys) are tracked in the working plan, not here. The emergency-bypass decision is
also tracked there.

Each item lists an owner column for the hospital to fill in. Nothing here should be built on invented clinical content.

## A. Clinical content (needs clinician sign-off)

| # | Item | Status | Notes |
|---|---|---|---|
| A1 | Drug-interaction table reviewed by a pharmacist | DECISION | Starter set only. Blocks any live prescribing. |
| A2 | Vaccine schedule checked against the national programme | DECISION | Ported from legacy. Blocks maternity vaccination. |
| A3 | Structured diagnoses (primary/secondary, provisional/confirmed) | OPEN | Needs a code-system decision. No codes to be invented. |
| A4 | ICD-10 coding | OPEN | Needs the WHO list, which is not in the project. |
| A5 | Triage vital-sign scales: BMI, pain score, MUAC, danger signs | DECISION | Needs the hospital's approved scale. |
| A6 | Early-warning score (nursing) threshold and escalation rules reviewed | DECISION | Scores are computed; the escalation policy is not clinically approved. |
| A7 | Lab reference ranges and flags reviewed per test | DECISION | Limits come from configuration; the hospital's own values are needed. |
| A8 | Surgical consent and checklist wording reviewed | DECISION | Consent PDFs are generated from templates. |

## B. Clinical records and flows

| # | Item | Status | Notes |
|---|---|---|---|
| B1 | HPI, history, review of systems, differential, follow-up, drafts | OPEN | Parity matrix section 4. |
| B2 | Orders framework for medication, imaging, procedure, referral, admission, follow-up | OPEN | Built for laboratory only. Cancellation and duplicate warnings missing. |
| B3 | Queue state "awaiting results" shown on the board | OPEN | Lab gate blocks completion; the board does not show it. |
| B4 | Encounter cancellation, transfer and reopen | OPEN | Parity matrix section 2. |
| B5 | Queue reassignment with history | OPEN | Parity matrix section 2. |
| B6 | Emergency queue separation and resuscitation flag | OPEN | Priority only today. |
| B7 | Unknown-identity emergency patients verified in the emergency flow | OPEN | Code exists, not exercised. |
| B8 | Safe patient merge with history preservation | IN PROGRESS | Merge links records; moving visits and identifiers is not done. |
| B9 | Guardians, next of kin, guarantor, family, language, accessibility | OPEN | Parity matrix section 1. |
| B10 | Allergies: unknown versus none status verified | OPEN | Recorded with history; status not verified. |
| B11 | Consent withdrawal evidence and privacy notices | OPEN | Recorded at triage for minors; withdrawal not built. |
| B12 | Patient documents | OPEN | Later increment in the plan. |
| B13 | Unified longitudinal record (diagnoses, medications, imaging, admissions, referrals, immunisation) | OPEN | Print file exists; most sections missing. |
| B14 | Labour and postnatal care | OPEN | Labour board exists; postnatal care not built. |
| B15 | Anaesthesia records | OPEN | Not built. |
| B16 | Care plans and nursing notes | OPEN | Not built. |
| B18 | Ward orders during a stay (labs, scans and medicines for a ward patient) without a consultation | OPEN | Stay is billed separately now; ordering from the ward is not built. |
| B19 | Scheduled doses and open nursing tasks, so discharge can check them | OPEN | Nursing has no dose schedule yet. Discharge does not check nursing tasks. |
| B17 | Medication administration record: review of workflow in a ward | OPEN | Built; not exercised in a browser. |

## C. Money and claims

| # | Item | Status | Notes |
|---|---|---|---|
| C1 | SHA (Social Health Authority) claims integration | DECISION | Claims are internal records only. Needs the SHA interface specification and an agreed workflow. |
| C2 | Radiology cancellation voids a provisional charge | OPEN | Today billing does that by hand. |
| C3 | Theatre stock adjustments need second-person approval | OPEN | Known limitation. |
| C4 | Refunds and exchanges for pharmacy and shop-like items | DECISION | Process not defined. |
| C5 | Insurance and credit-exception policy from the finance office | DECISION | Credit approval exists; the policy for when it is allowed is not written. |

## D. Integrations and devices

| # | Item | Status | Notes |
|---|---|---|---|
| D1 | Laboratory analyser interface (HL7 or vendor protocol) | DECISION | Needs the analysers in use. |
| D2 | Imaging: PACS integration and critical-result notification from the modality | OPEN | Critical in-app notification exists; PACS does not. |
| D3 | FHIR or HL7 export for other systems | OPEN | Not started. |
| D4 | Email and SMS notifications to patients | DECISION | Only in-app and staff email today. |
| D5 | Payment providers (M-Pesa and card) | DECISION | No provider integration in this repo. |
| D6 | National patient registry or ID lookup | DECISION | Out of scope until the hospital confirms the source. |

## E. Security, privacy and compliance

| # | Item | Status | Notes |
|---|---|---|---|
| E1 | Data Protection Act 2019 review (Kenya): lawful basis, retention, subject access, breach process | OPEN | Needs the hospital's data protection officer. |
| E2 | Partial national ID search | DECISION | Disabled by design. Confirm the rule with the hospital. |
| E3 | Penetration test and dependency audit | OPEN | Not yet run. |
| E4 | Review of session and browser authorisation settings for hospital networks | OPEN | Approved-browser flow is built and tested; not yet tried on site. |
| E5 | Access review: who holds which role, and how roles are removed when staff leave | OPEN | Process to be written. |
| E6 | Clinical safety review (hazard log) for the release | OPEN | Required before go-live. |

## F. Operations, reliability and deployment

| # | Item | Status | Notes |
|---|---|---|---|
| F1 | Downtime procedure: what staff do when the system is offline, and how records are back-filled | DRAFT | Draft template in `docs/operations.md` section 2. Not reviewed; hospital staff must sign off. Required before pilot. |
| F2 | Backup restore rehearsed end to end, with timings | PARTIAL | Rehearsed on scratch DB (`docs/operations.md` section 1). Production-size timings and the `dbbackup` restore still open. |
| F3 | Monitoring, alerting and log retention | OPEN | Scheduler job logs exist; no external monitoring. |
| F4 | Production deployment on a hospital network: hardware, TLS, network segmentation | OPEN | Docker file exists; checklist in `docs/operations.md` section 4; no site runbook. |
| F5 | Load test at expected peak (registration and triage hours) | OPEN | Not run. |
| F6 | Scheduler and advisory-lock behaviour under restarts verified | OPEN | Tested in unit tests; not on a real server. |
| F7 | Label printers and receipt printers tested on site | OPEN | Label layouts have no automated tests. |

## G. Testing and quality

| # | Item | Status | Notes |
|---|---|---|---|
| G1 | Browser test of every screen the pilot department uses | OPEN | Overlaps with the critical-journey tests in the working plan. |
| G2 | Accessibility check (keyboard, contrast, screen reader) | OPEN | Not run. |
| G3 | Test data that mirrors real hospital volumes | OPEN | Seed data exists; volumes not modelled. |
| G4 | Usability sessions with nurses, doctors and pharmacists | OPEN | Not run. |

## H. Pilot and rollout

| # | Item | Status | Notes |
|---|---|---|---|
| H1 | Choose a pilot department and a parallel paper process | DECISION | Hospital decision. |
| H2 | Staff training material and sign-off | OPEN | Not started. |
| H3 | Go-live checklist with clinical, finance and IT sign-off | OPEN | Not started. |
| H4 | Support rota and escalation path during the pilot | OPEN | Hospital decision. |
| H5 | Pilot review criteria agreed before the pilot starts | OPEN | Not started. |
