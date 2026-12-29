"""
Narrative for the system handbook. Plain language, one section per part of the system.

Each section lists the navigation screens it refers to (by URL name, as in hospital_system/navigation.py).
Screens are shown with their live path and the capability needed to open them. Keep statements to what the
code does. Clinical content (drug interactions, vaccine schedules, vital-sign scales, diagnosis codes) is
not described here: clinicians sign those off, and the handbook only says where they live.
"""

SECTIONS = [
    {
        "slug": "getting-started",
        "title": "Getting started",
        "summary": "Accounts, approval and signing in.",
        "paragraphs": [
            "HCMS is used from approved browsers only. Before a new member of staff can use it, an administrator "
            "approves their account and roles, and then approves the browser they use.",
            "The full step-by-step guide for accounts and browser approval is at /access/help/. It is public, "
            "so people can read it before they have an account.",
            "Every person signs in with their own account. Nobody shares a login. Staff must sign out before "
            "another person signs in on the same browser.",
        ],
        "screens": ["dashboards:overview", "staff:profile", "access:backup_codes"],
    },
    {
        "slug": "roles",
        "title": "Roles and permissions",
        "summary": "What each role may do, and why the system checks capabilities rather than role names.",
        "paragraphs": [
            "A role is a named group of capabilities. An administrator assigns roles when approving an account. "
            "A person may hold more than one role.",
            "Every screen and every action checks a capability on the server. Hiding a button in the page is not "
            "a security control; the server refuses the action if the capability is missing.",
            "The rules file defines which roles hold which capabilities. The table on the roles page is read from "
            "that file, so it always shows the current rules.",
            "Some roles are assigned by an administrator only and cannot be requested at registration. That is "
            "shown in the role table.",
        ],
        "screens": ["dashboards:role_guide", "staff:queue", "staff:list"],
    },
    {
        "slug": "patients",
        "title": "Patients and registration",
        "summary": "Registering a patient, finding a record, and corrections.",
        "paragraphs": [
            "Reception registers a patient once. The system checks for an exact duplicate before saving, and "
            "a hospital number is issued at registration.",
            "A patient who is a minor needs a consent record from a parent or guardian. The consent relationship "
            "is recorded with the patient.",
            "Corrections to a patient's details are recorded as new entries that show who made the change and why. "
            "The earlier details are kept.",
            "The full record of a patient is shown only to staff who hold the full-record capability. Printing a "
            "record needs its own capability.",
        ],
        "screens": ["patients:home", "patients:register", "patients:overview", "patients:manage"],
    },
    {
        "slug": "triage",
        "title": "Triage and the queue",
        "summary": "Taking vital signs, priority, and sending patients to a room.",
        "paragraphs": [
            "Triage records a patient's vital signs and a priority. Each visit is placed on the queue at its "
            "priority level.",
            "The triage board shows the queue of patients waiting.",
            "The vital-sign ranges shown on screen are reference values. Clinicians must review them before use "
            "(see Clinical content below).",
        ],
        "screens": ["triage:queue"],
    },
    {
        "slug": "consultation",
        "title": "Consultation and admission",
        "summary": "The doctor's room, orders, visit completion and the decision to admit.",
        "paragraphs": [
            "A doctor works from their own dashboard. Each consultation belongs to one visit.",
            "A doctor who orders a lab test or scan can pause the consultation until the result is released. The "
            "patient keeps their place with that doctor, and the doctor can call the next patient. When the last "
            "pending result is released, the doctor is notified and resumes the consultation themselves. Nothing "
            "resumes automatically.",
            "A patient can be prescribed from the hospital formulary, or as an external purchase that the patient "
            "buys outside. The hospital does not supply, stock or bill external purchases. The prescriber confirms "
            "the allergy check and gives a reason if the medicine is also on the formulary.",
            "Admission is a doctor's decision. It can only be made from an active consultation, and the reason "
            "must be at least 100 characters. The rule is enforced in the service that admits the patient, not "
            "only on the screen.",
            "Discharge is refused while the visit still has open lab or imaging orders, open surgical cases, or "
            "prescriptions that have not been dispensed or cancelled.",
            "Handover is where a clinician passes patients to the next shift.",
        ],
        "screens": ["doctors_portal:dashboard", "doctors_portal:handover"],
    },
    {
        "slug": "laboratory",
        "title": "Laboratory",
        "summary": "Samples, results, and the two-person rule for verifying them.",
        "paragraphs": [
            "The laboratory worklist moves each order through collection, receipt, result entry and verification.",
            "Whether a result must be verified by someone other than the person who entered it is set in Settings, "
            "under Result verification. It is off by default, so one person may enter and verify a result. When it is "
            "on, the system refuses verification by the person who entered the result or wrote the report.",
            "Before a result can be verified, the written report must be at least 100 characters.",
            "A released result is never overwritten. If it was wrong, a correction is added and the original stays "
            "on record.",
            "Test prices and the test catalogue are managed in the administration hub.",
        ],
        "screens": ["lab:worklist", "lab:catalogue"],
    },
    {
        "slug": "imaging",
        "title": "Imaging and radiology",
        "summary": "Imaging orders, reports, and uploaded studies.",
        "paragraphs": [
            "The imaging worklist shows orders from performing a study through to a verified report.",
            "Images are uploaded on the study, with the Upload images action. They can be DICOM, PDF, PNG or JPEG "
            "files, up to 500 MB each. The system checks the file "
            "content, not only its name, and stores a SHA-256 fingerprint so the file can be checked later.",
            "Files are stored outside the public web folder and are served only to staff with the right "
            "capability. Every view, download and upload is recorded in the audit log.",
        ],
        "screens": ["radiology:worklist", "radiology:catalogue"],
    },
    {
        "slug": "pharmacy",
        "title": "Pharmacy and medicines",
        "summary": "Dispensing, stock, serial numbers and the one-pharmacist check.",
        "paragraphs": [
            "A prescription is either from the hospital formulary or an external prescription. External prescriptions "
            "are recorded for information only. They are never dispensed or billed by the hospital.",
            "A pharmacist checks and dispenses each prescription. The check is done by one pharmacist, by design.",
            "Stock is held in batches with expiry dates. When dispensing without a chosen serial, the system draws "
            "from the batch that expires soonest and has enough doses.",
            "Medicines and stock are shown together. The serial list shows individual tracked units.",
        ],
        "screens": ["pharmacy:worklist", "pharmacy:stock"],
    },
    {
        "slug": "wards",
        "title": "Wards, beds and admission",
        "summary": "Beds, transfers, bed-days and discharge.",
        "paragraphs": [
            "Admission opens a ward stay. Bed-days and the balance for the stay are charged to that stay, and "
            "discharge closes it.",
            "Reception cannot open a ward stay. Only an admission decision from a doctor does.",
            "Discharge is refused while the visit has open lab or imaging orders, open surgical cases, or unsettled "
            "charges. A charge that is still provisional counts as unsettled.",
            "Bed-days are posted by a scheduled job. Running the job twice does not post a day twice.",
        ],
        "screens": ["wards:board", "wards:occupancy"],
    },
    {
        "slug": "nursing",
        "title": "Nursing",
        "summary": "The admitted-patient census and nursing tasks.",
        "paragraphs": [
            "The census lists admitted patients for nursing staff to follow up.",
            "Nursing tasks are not yet checked against scheduled doses, because that model is not built. Nurses must "
            "record doses according to the ward's own procedure until it is.",
        ],
        "screens": ["nursing:census"],
    },
    {
        "slug": "maternity",
        "title": "Maternity and newborns",
        "summary": "Pregnancies, labour, newborn vitals and the after-birth report.",
        "paragraphs": [
            "Each pregnancy and labour is recorded from the maternity list and the labour board.",
            "A baby who has no name yet can be recorded under a temporary name.",
            "Newborn vitals are checked against reference ranges. Clinicians must review those ranges before use.",
            "The after-birth report is a PDF generated from the record. Downloading it is recorded in the audit log.",
        ],
        "screens": ["maternity:list", "maternity:temporary_children", "maternity:labour"],
    },
    {
        "slug": "surgery",
        "title": "Theatre and surgery",
        "summary": "Booking, pre-operative checks, consent, the safety checkpoints and sign-off.",
        "paragraphs": [
            "A surgical case is booked from the theatre list, with a procedure from the procedure catalogue.",
            "Before a case can start, pre-operative vitals must be recorded, an anaesthetist must be assigned, and "
            "consent must be complete. For a minor, consent is signed by a parent or legal guardian.",
            "The team records the time-out, incision, closure and sign-out in that order. Sign-off needs the "
            "sign-out, and the surgeon and the anaesthetist must be different people.",
            "The owed balance and the patient's age are shown on the case.",
        ],
        "screens": ["surgery:list", "surgery:stock", "surgery:catalogue"],
    },
    {
        "slug": "billing",
        "title": "Billing and payments",
        "summary": "Charges, payments, refunds, balances and the gates that depend on them.",
        "paragraphs": [
            "Money is only ever added. Charges, payments and refunds are new entries. Nothing is deleted.",
            "The balance of a visit is the approved charges, less the payments, plus the refunds. A positive balance "
            "is owed by the patient. A negative balance is owed back to the patient.",
            "Payment methods are cash and M-Pesa. An M-Pesa payment must carry a reference, which is recorded by hand. "
            "The system does not yet connect to M-Pesa itself.",
            "Lab and imaging are released only when the billing gate allows it. Discharge is refused while the visit "
            "has unsettled charges.",
            "Each price is held on the item it belongs to, and every change to a price keeps its history.",
        ],
        "screens": ["billing:desk", "billing:unpriced", "billing:prices"],
    },
    {
        "slug": "claims",
        "title": "SHA claims",
        "summary": "Internal records of claims to the Social Health Authority.",
        "paragraphs": [
            "A claim record is prepared from the approved charges on a visit. The amount is the approved total of that visit.",
            "Only one open claim can exist for a visit at a time.",
            "The system does not connect to SHA. The submission and the decision are recorded by hand, using the "
            "response SHA gives.",
        ],
        "screens": ["claims:list"],
    },
    {
        "slug": "shifts",
        "title": "Shifts and locations",
        "summary": "Clocking in and out, rest between shifts, and who is on duty.",
        "paragraphs": [
            "Staff clock in to a location. The rules file sets how many locations one person may hold at once, the "
            "maximum shift length, and the rest needed between shifts.",
            "A shift that is left open is closed automatically by a scheduled job at the time set in the rules.",
            "The staff-on-duty board shows who is clocked in, and where.",
        ],
        "screens": ["clocking:clock_in", "clocking:board", "dashboards:personal", "clocking:locations"],
    },
    {
        "slug": "administration",
        "title": "Administration",
        "summary": "The hub for approvals, catalogues, prices, locations, browsers and audit.",
        "paragraphs": [
            "The administration hub lists only the cards the signed-in person may open. Each card checks its own "
            "capability when opened.",
            "Staff requests are approved or declined from the queue. A decline needs a reason.",
            "The data manager lets administrators view and correct reference records. It has no delete action. "
            "Money fields change only through the price service, so every change keeps its history.",
            "Emergency access is for administrators only. Each use is recorded and alerted to administrators by email.",
        ],
        "screens": ["administration:hub", "staff:queue", "patients:approvals", "dashboards:rules",
                    "staff:list", "access:browsers", "access:emergency"],
    },
    {
        "slug": "audit-and-safety",
        "title": "Audit and safety rules",
        "summary": "What is recorded, what is never deleted, and the rules that protect patients and money.",
        "paragraphs": [
            "Every change of state is recorded in the audit log with a named action and the person who made it. "
            "Entries are linked in a chain, so a gap or an edit can be detected.",
            "Nothing clinical or financial is deleted. Corrections are added as new entries that record who made them and why. "
            "Released results are amended, not overwritten. Payments are append-only.",
            "Pharmacy checks and surgical sign-off always need a second person. Lab and radiology verification need a "
            "second person only when Settings turns that on.",
            "A doctor with patients still assigned to them cannot clock out, be closed automatically at the shift limit, "
            "or be deactivated. They must close each consultation or hand the patients to another doctor first.",
            "Admission needs a doctor's decision from an active consultation. Each rule is enforced in the service, "
            "so it applies whatever screen is used.",
        ],
        "screens": ["administration:hub"],
    },
    {
        "slug": "notifications-and-jobs",
        "title": "Notifications and scheduled jobs",
        "summary": "In-app alerts, emails, and the jobs that run in the background.",
        "paragraphs": [
            "Notifications appear in the notifications area of the screen, and some are also sent by email.",
            "Scheduled jobs run in the background, for example to post bed-days, close overdue shifts, and make backups. "
            "Each job can run twice without doing its work twice. Times are set in the rules file.",
            "A failed backup raises an alert to the administrators.",
        ],
        "screens": [],
    },
    {
        "slug": "dashboards",
        "title": "Dashboards and reports",
        "summary": "The overview, department dashboards and the admin dashboard.",
        "paragraphs": [
            "Each person sees the dashboards their roles allow. The overview is the starting point.",
            "Department dashboards show the work of one department. The admin dashboard shows system-wide figures and is "
            "for administrators.",
        ],
        "screens": ["dashboards:overview", "dashboards:admin"],
    },
    {
        "slug": "clinical-content",
        "title": "Clinical content that needs review",
        "summary": "Reference content that clinicians must check before the system is used for care.",
        "paragraphs": [
            "The following content is reference data, not clinical advice. It must be reviewed and signed off by "
            "clinicians before live use: the drug-interaction table, the vaccine schedule, the vital-sign scales, "
            "and diagnosis codes.",
            "Until a clinician has signed each one off, the system marks it as needing review. Nobody should invent "
            "or change these values to make a screen work.",
        ],
        "screens": [],
    },
]
