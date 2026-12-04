# Patient file parity checklist

Compares the combined patient file (`patients/file.html`, view `patients.views.patient_file`) with the
legacy record (`templates/core_patients/patient_record.html`). Checked by reading both templates and views.
Browser screenshots side by side have **not** been taken yet; that needs a browser run.

| Legacy section | Combined | Status |
|---|---|---|
| Header with name, hospital number, status | Header in `file.html` | Present |
| Allergy banner (active allergies only) | Allergies panel, active only | Present |
| Account summary (all visits) | Account summary with owed total | Present |
| Per-visit: chief complaint | Chief complaint line | Present |
| Triage and vitals | Triage and vitals | Present |
| Consultation note: presenting complaint, examination, diagnosis, plan | Same four fields | Present, see difference below |
| Consultation note addenda (corrections) | Now shown under the note it corrects | **Fixed in this phase** |
| Laboratory orders | Laboratory | Present |
| Imaging orders | Imaging | Present |
| Prescriptions | Prescriptions | Present |
| Admission and transfers | Admission | Present |
| Theatre cases | Theatre | Present (case list only) |
| Charges and payments per visit | Billed, paid and balance per visit | Present |
| Printed-by and print time | Print view `patients:print_file` | Present |

## Known differences (not changed in this phase)

- Legacy notes use HPI, review of systems, working diagnosis and management plan as separate fields. The combined
  note model uses presenting complaint, examination, diagnosis and plan. Changing the fields needs a migration
  and a decision on how existing notes map. Not done without your approval.
- Theatre section lists cases only. Consent, sign-off, complications and stock used are on the case page
  (`surgery:case`), not in the file.
- Maternity pregnancies, deliveries and newborn vaccinations are not in the file. The legacy record did not have
  them either, so this is an addition, not a gap.

## Not verified

- Visual layout against the legacy record (needs screenshots).
- Print layout on paper.
