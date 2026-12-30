"""
THE single source of truth for HCMS rules.

Data only. No logic, no imports, no functions. Other code reads these values
through rules/__init__.py and never hard-codes a role name, capability, number
or switch. A test (tests/test_principles.py) fails if that happens.

Sections marked SUPERUSER_ONLY may only be changed by a superuser.
Values here are a DRAFT where the design says "to be reviewed" (see the
role matrix review in the staff decisions document).
"""

# ---------------------------------------------------------------------------
# Identifiers. Code refers to these constants, never to raw strings.
# ---------------------------------------------------------------------------


class Role:
    RECEPTION = "RECEPTION"
    TRIAGE_NURSE = "TRIAGE_NURSE"
    DOCTOR = "DOCTOR"
    NURSE = "NURSE"
    PHARMACIST = "PHARMACIST"
    PHARMACY_MANAGER = "PHARMACY_MANAGER"
    RADIOLOGIST = "RADIOLOGIST"
    BILLING = "BILLING"
    LAB_TECHNICIAN = "LAB_TECHNICIAN"
    LAB_SUPERVISOR = "LAB_SUPERVISOR"
    ADMIN = "ADMIN"


class Cap:
    SHIFT_CLOCK = "shift.clock"
    DATA_MANAGE = "data.manage"
    PATIENT_REGISTER = "patient.register"
    PATIENT_VIEW = "patient.view"
    FULL_RECORD = "record.full_view"
    RECORD_PRINT = "record.print"
    CLINICAL_CONSULT = "clinical.consult"
    CLINICAL_ADMIT = "admission.decide"
    NURSE_ADMINISTER = "clinical.administer"
    TRIAGE_RECORD = "triage.record"
    TRIAGE_CANCEL = "triage.cancel"
    PHARMACY_DISPENSE = "pharmacy.dispense"
    RADIOLOGY_REPORT = "radiology.report"
    BILLING_POST = "billing.post"
    BILLING_PAY = "billing.pay"
    BILLING_REFUND = "billing.refund"
    BILLING_CREDIT = "billing.credit"
    BILLING_PRICES = "billing.prices"
    BILLING_LEAD = "billing.lead"
    ENCOUNTER_OPEN = "encounter.open"
    TRIAGE_CALL = "triage.call"
    LAB_RECEIVE = "lab.receive"
    LAB_ENTER_RESULT = "lab.enter_result"
    LAB_VERIFY = "lab.verify"
    LAB_AMEND = "lab.amend"
    LAB_ORDER = "lab.order"
    LAB_COLLECT = "lab.collect"
    LAB_CATALOGUE = "lab.catalogue"
    PHARMACY_PRESCRIBE = "pharmacy.prescribe"
    PHARMACY_CATALOGUE = "pharmacy.catalogue"
    PHARMACY_STOCK = "pharmacy.stock"
    PHARMACY_RECEIVE = "pharmacy.receive"
    PHARMACY_APPROVE = "pharmacy.approve"
    RADIOLOGY_ORDER = "radiology.order"
    RADIOLOGY_PERFORM = "radiology.perform"
    RADIOLOGY_VERIFY = "radiology.verify"
    RADIOLOGY_CATALOGUE = "radiology.catalogue"
    WARD_CONFIGURE = "ward.configure"
    BED_MANAGE = "bed.manage"
    ADMISSION_TRANSFER = "admission.transfer"
    MATERNITY_RECORD = "maternity.record"
    MATERNITY_CATALOGUE = "maternity.catalogue"
    SURGERY_BOOK = "surgery.book"
    SURGERY_RECORD = "surgery.record"
    SURGERY_CATALOGUE = "surgery.catalogue"
    CLAIM_MANAGE = "claim.manage"
    BEDDAY_POST = "bedday.post"
    STAFF_APPROVE = "staff.approve_registration"
    STAFF_ASSIGN_ROLES = "staff.assign_roles"
    STAFF_DEACTIVATE = "staff.deactivate"
    STAFF_REACTIVATE = "staff.reactivate"
    LOCATIONS_MANAGE = "locations.manage"
    DASHBOARD_ADMIN = "dashboard.admin"
    AUDIT_VIEW = "audit.view"
    RULES_VIEW = "rules.view"
    RULES_EDIT = "rules.edit"
    BROWSERS_MANAGE = "browsers.manage"
    PATIENT_CORRECT = "patient.correct"
    PATIENT_VOID = "patient.void"
    ALLERGY_RECORD = "allergy.record"
    DEATH_REQUEST = "patient.death.request"
    DEATH_APPROVE = "patient.death.approve"


class DeptKind:
    CLINICAL = "CLINICAL"
    DIAGNOSTIC = "DIAGNOSTIC"
    PHARMACY = "PHARMACY"
    WARD = "WARD"
    BILLING = "BILLING"
    ADMIN = "ADMIN"


class NotifKind:
    SHIFT_AUTO_CLOSED = "SHIFT_AUTO_CLOSED"
    CAPACITY_FLAG = "CAPACITY_FLAG"
    UNPAID_CHARGES = "UNPAID_CHARGES"
    REGISTRATION_PENDING = "REGISTRATION_PENDING"
    REGISTRATION_WINDOW_CLOSED = "REGISTRATION_WINDOW_CLOSED"
    SHIFT_SUMMARY = "SHIFT_SUMMARY"
    BACKUP_FAILED = "BACKUP_FAILED"
    ACCOUNT_APPROVED = "ACCOUNT_APPROVED"
    ACCOUNT_DECLINED = "ACCOUNT_DECLINED"
    SECURITY_ALERT = "SECURITY_ALERT"
    PATIENT_DEATH_PENDING = "PATIENT_DEATH_PENDING"
    PATIENT_DUPLICATE_REVIEW = "PATIENT_DUPLICATE_REVIEW"
    CRITICAL_RESULT = "CRITICAL_RESULT"
    RESULT_RELEASED = "RESULT_RELEASED"
    RESULT_CORRECTED = "RESULT_CORRECTED"
    LONG_WAIT = "LONG_WAIT"
    REFERRAL = "REFERRAL"
    UNREPORTED_SCAN = "UNREPORTED_SCAN"
    PATIENT_ASSIGNED = "PATIENT_ASSIGNED"
    CLOCKOUT_DEFERRED = "CLOCKOUT_DEFERRED"
    RESULTS_READY = "RESULTS_READY"


class LocKind:
    ROOM = "ROOM"
    DESK = "DESK"
    BAY = "BAY"
    LAB_BENCH = "LAB_BENCH"
    ANALYSER = "ANALYSER"
    SAMPLE_STORE = "SAMPLE_STORE"
    THEATRE = "THEATRE"
    STATION = "STATION"
    WAITING_AREA = "WAITING_AREA"
    ROAMING = "ROAMING"


# ---------------------------------------------------------------------------
# Roles. The code appears in employee IDs and is FIXED: never rename a code.
# ---------------------------------------------------------------------------

ROLES = {
    Role.RECEPTION: {
        "code": "REC",
        "label": "Reception / Registry",
        "requestable": True,
    },
    Role.TRIAGE_NURSE: {"code": "TRI", "label": "Triage Nurse", "requestable": True},
    Role.DOCTOR: {"code": "DOC", "label": "Physician", "requestable": True},
    Role.NURSE: {"code": "NUR", "label": "Ward / Injection Nurse", "requestable": True},
    Role.PHARMACIST: {"code": "PHA", "label": "Pharmacist", "requestable": True},
    Role.PHARMACY_MANAGER: {
        "code": "PHM",
        "label": "Pharmacy manager",
        "requestable": True,
    },
    Role.RADIOLOGIST: {"code": "RAD", "label": "Radiologist", "requestable": True},
    Role.BILLING: {"code": "BIL", "label": "Billing Officer", "requestable": True},
    Role.LAB_TECHNICIAN: {
        "code": "LAB",
        "label": "Laboratory technician",
        "requestable": False,
    },
    Role.LAB_SUPERVISOR: {
        "code": "LSU",
        "label": "Laboratory supervisor",
        "requestable": False,
    },
    Role.ADMIN: {"code": "ADM", "label": "System Administrator", "requestable": False},
}

# ---------------------------------------------------------------------------
# Capabilities per role. The only place a role is linked to what it may do.
# ---------------------------------------------------------------------------

CAPABILITIES = {
    Role.RECEPTION: [
        Cap.SHIFT_CLOCK,
        Cap.PATIENT_REGISTER,
        Cap.PATIENT_VIEW,
        Cap.FULL_RECORD,
        Cap.RECORD_PRINT,
        Cap.ENCOUNTER_OPEN,
        Cap.TRIAGE_CANCEL,
    ],
    Role.TRIAGE_NURSE: [
        Cap.SHIFT_CLOCK,
        Cap.PATIENT_VIEW,
        Cap.TRIAGE_RECORD,
        Cap.ALLERGY_RECORD,
        Cap.LAB_COLLECT,
    ],
    Role.DOCTOR: [
        Cap.SHIFT_CLOCK,
        Cap.PATIENT_VIEW,
        Cap.FULL_RECORD,
        Cap.RECORD_PRINT,
        Cap.CLINICAL_CONSULT,
        Cap.CLINICAL_ADMIT,
        Cap.TRIAGE_CALL,
        Cap.ALLERGY_RECORD,
        Cap.DEATH_REQUEST,
        Cap.LAB_ORDER,
        Cap.PHARMACY_PRESCRIBE,
        Cap.RADIOLOGY_ORDER,
        Cap.MATERNITY_RECORD,
        Cap.SURGERY_BOOK,
        Cap.SURGERY_RECORD,
    ],
    Role.NURSE: [
        Cap.SHIFT_CLOCK,
        Cap.PATIENT_VIEW,
        Cap.NURSE_ADMINISTER,
        Cap.ALLERGY_RECORD,
        Cap.DEATH_REQUEST,
        Cap.LAB_COLLECT,
        Cap.BED_MANAGE,
        Cap.ADMISSION_TRANSFER,
        Cap.MATERNITY_RECORD,
        Cap.SURGERY_RECORD,
    ],
    Role.PHARMACIST: [
        Cap.SHIFT_CLOCK,
        Cap.PATIENT_VIEW,
        Cap.PHARMACY_DISPENSE,
        Cap.PHARMACY_CATALOGUE,
        Cap.PHARMACY_STOCK,
    ],
    Role.PHARMACY_MANAGER: [
        Cap.SHIFT_CLOCK,
        Cap.PATIENT_VIEW,
        Cap.PHARMACY_DISPENSE,
        Cap.PHARMACY_CATALOGUE,
        Cap.PHARMACY_STOCK,
        Cap.PHARMACY_RECEIVE,
        Cap.PHARMACY_APPROVE,
    ],
    Role.RADIOLOGIST: [
        Cap.SHIFT_CLOCK,
        Cap.PATIENT_VIEW,
        Cap.RADIOLOGY_REPORT,
        Cap.RADIOLOGY_PERFORM,
        Cap.RADIOLOGY_VERIFY,
        Cap.RADIOLOGY_CATALOGUE,
    ],
    Role.BILLING: [
        Cap.BILLING_CREDIT,
        Cap.SHIFT_CLOCK,
        Cap.PATIENT_VIEW,
        Cap.BILLING_POST,
        Cap.BILLING_PAY,
        Cap.BILLING_REFUND,
        Cap.BILLING_PRICES,
        Cap.CLAIM_MANAGE,
        Cap.BEDDAY_POST,
    ],
    Role.LAB_TECHNICIAN: [
        Cap.SHIFT_CLOCK,
        Cap.PATIENT_VIEW,
        Cap.FULL_RECORD,
        Cap.LAB_RECEIVE,
        Cap.LAB_ENTER_RESULT,
    ],
    Role.LAB_SUPERVISOR: [
        Cap.SHIFT_CLOCK,
        Cap.PATIENT_VIEW,
        Cap.FULL_RECORD,
        Cap.LAB_RECEIVE,
        Cap.LAB_ENTER_RESULT,
        Cap.LAB_VERIFY,
        Cap.LAB_AMEND,
        Cap.LAB_CATALOGUE,
    ],
    Role.ADMIN: [
        Cap.SHIFT_CLOCK,
        Cap.DATA_MANAGE,
        Cap.PATIENT_REGISTER,
        Cap.PATIENT_VIEW,
        Cap.FULL_RECORD,
        Cap.RECORD_PRINT,
        Cap.CLINICAL_CONSULT,
        Cap.CLINICAL_ADMIT,
        Cap.NURSE_ADMINISTER,
        Cap.TRIAGE_RECORD,
        Cap.PHARMACY_DISPENSE,
        Cap.RADIOLOGY_REPORT,
        Cap.BILLING_POST,
        Cap.BILLING_PAY,
        Cap.BILLING_REFUND,
        Cap.BILLING_CREDIT,
        Cap.BILLING_PRICES,
        Cap.BILLING_LEAD,
        Cap.ENCOUNTER_OPEN,
        Cap.TRIAGE_CANCEL,
        Cap.TRIAGE_CALL,
        Cap.LAB_RECEIVE,
        Cap.LAB_ENTER_RESULT,
        Cap.LAB_VERIFY,
        Cap.LAB_AMEND,
        Cap.LAB_ORDER,
        Cap.LAB_COLLECT,
        Cap.LAB_CATALOGUE,
        Cap.PHARMACY_PRESCRIBE,
        Cap.PHARMACY_CATALOGUE,
        Cap.PHARMACY_STOCK,
        Cap.PHARMACY_RECEIVE,
        Cap.PHARMACY_APPROVE,
        Cap.RADIOLOGY_ORDER,
        Cap.RADIOLOGY_PERFORM,
        Cap.RADIOLOGY_VERIFY,
        Cap.RADIOLOGY_CATALOGUE,
        Cap.WARD_CONFIGURE,
        Cap.BED_MANAGE,
        Cap.ADMISSION_TRANSFER,
        Cap.MATERNITY_RECORD,
        Cap.MATERNITY_CATALOGUE,
        Cap.SURGERY_BOOK,
        Cap.SURGERY_RECORD,
        Cap.SURGERY_CATALOGUE,
        Cap.CLAIM_MANAGE,
        Cap.BEDDAY_POST,
        Cap.STAFF_APPROVE,
        Cap.STAFF_ASSIGN_ROLES,
        Cap.STAFF_DEACTIVATE,
        Cap.STAFF_REACTIVATE,
        Cap.LOCATIONS_MANAGE,
        Cap.DASHBOARD_ADMIN,
        Cap.AUDIT_VIEW,
        Cap.RULES_VIEW,
        Cap.RULES_EDIT,
        Cap.BROWSERS_MANAGE,
        Cap.PATIENT_CORRECT,
        Cap.PATIENT_VOID,
        Cap.ALLERGY_RECORD,
        Cap.DEATH_REQUEST,
        Cap.DEATH_APPROVE,
    ],
}

# ---------------------------------------------------------------------------
# Which department kinds each role may be placed in. Stops Reception being
# placed in a diagnostic laboratory, for example.   (DRAFT: to be reviewed)
# ---------------------------------------------------------------------------

ROLE_DEPARTMENT_KINDS = {
    Role.RECEPTION: [DeptKind.CLINICAL, DeptKind.ADMIN],
    Role.TRIAGE_NURSE: [DeptKind.CLINICAL],
    Role.DOCTOR: [DeptKind.CLINICAL, DeptKind.WARD, DeptKind.DIAGNOSTIC],
    Role.NURSE: [DeptKind.WARD, DeptKind.CLINICAL],
    Role.PHARMACIST: [DeptKind.PHARMACY],
    Role.PHARMACY_MANAGER: [DeptKind.PHARMACY],
    Role.RADIOLOGIST: [DeptKind.DIAGNOSTIC],
    Role.BILLING: [DeptKind.BILLING, DeptKind.ADMIN],
    Role.LAB_TECHNICIAN: [DeptKind.DIAGNOSTIC],
    Role.LAB_SUPERVISOR: [DeptKind.DIAGNOSTIC],
    Role.ADMIN: [
        DeptKind.CLINICAL,
        DeptKind.DIAGNOSTIC,
        DeptKind.PHARMACY,
        DeptKind.WARD,
        DeptKind.BILLING,
        DeptKind.ADMIN,
    ],
}

DEPARTMENT_KINDS = {
    DeptKind.CLINICAL: "Clinical",
    DeptKind.DIAGNOSTIC: "Diagnostic",
    DeptKind.PHARMACY: "Pharmacy",
    DeptKind.WARD: "Ward",
    DeptKind.BILLING: "Billing",
    DeptKind.ADMIN: "Administration",
}

# ---------------------------------------------------------------------------
# Location kinds. Capacity is set per location in the database; this only
# gives the suggested starting value shown in the admin form.
# ---------------------------------------------------------------------------

LOCATION_KINDS = {
    LocKind.ROOM: {"label": "Room", "suggested_capacity": 1},
    LocKind.DESK: {"label": "Desk", "suggested_capacity": 1},
    LocKind.BAY: {"label": "Bay", "suggested_capacity": 1},
    LocKind.LAB_BENCH: {"label": "Lab bench", "suggested_capacity": 1},
    LocKind.ANALYSER: {"label": "Analyser", "suggested_capacity": 1},
    LocKind.SAMPLE_STORE: {"label": "Sample store", "suggested_capacity": 2},
    LocKind.THEATRE: {"label": "Theatre", "suggested_capacity": 1},
    LocKind.STATION: {"label": "Station", "suggested_capacity": 1},
    LocKind.WAITING_AREA: {"label": "Waiting area", "suggested_capacity": 6},
    LocKind.ROAMING: {"label": "Roaming (site-wide)", "suggested_capacity": 1},
}

# ---------------------------------------------------------------------------
# Shifts and clocking
# ---------------------------------------------------------------------------

# Result verification. The default is that one person may enter and verify a result. Turn a flag on in
# Settings to require a second person for that module. Clinical sign-off is the hospital's decision.
VERIFICATION = {"lab_second_verifier": False, "radiology_second_verifier": False}

# Maker-checker. The person who asks for a change (a refund, a stock adjustment, a newborn name correction, a
# death record, a refund payout) cannot approve it themselves unless this is turned on in Settings.
CHECKER = {"self_approval_allowed": False}

SHIFT = {
    "max_hours": 15,  # auto-close cap, measured from clock-in
    "min_rest_hours": 9,  # clock-out to next clock-in
    "standard_hours": 8,  # hours before a shift counts as overtime
    "max_locations_at_once": 1,
}

# ---------------------------------------------------------------------------
# Registration. SUPERUSER_ONLY.
# "open" and "opened_at" are changed only through the superuser rules editor.
# Registration closes automatically once opened_at + auto_close_hours has passed.
# ---------------------------------------------------------------------------

REGISTRATION = {  # SUPERUSER_ONLY
    "open": False,
    "opened_at": None,  # ISO datetime string when opened, or None
    "auto_close_hours": 72,
}

# ---------------------------------------------------------------------------
# Email. SUPERUSER_ONLY. "console" prints codes to the server log (development).
# "smtp" uses the hospital's internal relay. Nothing is sent outside the network.
# ---------------------------------------------------------------------------

EMAIL = {  # SUPERUSER_ONLY
    "mode": "console",  # "console" or "smtp"
    "username": "",  # Google account address used to sign in to SMTP
    "relay_host": "smtp.gmail.com",
    "relay_port": 587,
    "from_address": "",  # blank means the sign-in address
    "otp_minutes": 10,
}

# ---------------------------------------------------------------------------
# Admin account creation. Only a superuser may create an ADMIN role assignment
# or an admin account.
# ---------------------------------------------------------------------------

ADMIN_CREATION = {  # SUPERUSER_ONLY
    "creatable_by": "superuser",
}

# Notification kinds shown to users. Labels appear in the notifications bell.
NOTIFICATION_KINDS = [
    ("SHIFT_AUTO_CLOSED", "Shift closed automatically"),
    ("CAPACITY_FLAG", "Location full"),
    ("UNPAID_CHARGES", "Unpaid charges on an admitted patient"),
    ("REGISTRATION_PENDING", "Registration requests waiting"),
    ("REGISTRATION_WINDOW_CLOSED", "Registration window closed"),
    ("SHIFT_SUMMARY", "Shift summary"),
    ("BACKUP_FAILED", "Database backup failed"),
    ("ACCOUNT_APPROVED", "Account approved"),
    ("ACCOUNT_DECLINED", "Account declined"),
    ("SECURITY_ALERT", "Security alert"),
    ("PATIENT_DEATH_PENDING", "Death record waiting for approval"),
    ("PATIENT_DUPLICATE_REVIEW", "Possible duplicate patient to review"),
    ("CRITICAL_RESULT", "Critical result needs acknowledgement"),
    ("RESULT_RELEASED", "Lab results released"),
    ("RESULT_CORRECTED", "Lab result corrected after release"),
    ("LONG_WAIT", "Priority patient waiting over 30 minutes"),
    ("REFERRAL", "Patient referred to you"),
    ("UNREPORTED_SCAN", "Scan not reported after 4 hours"),
    ("PATIENT_ASSIGNED", "Patient assigned to you"),
    ("CLOCKOUT_DEFERRED", "Shift kept open for assigned patients"),
    ("RESULTS_READY", "Results back for a paused consultation"),
]

# ---------------------------------------------------------------------------
# Patients. ADULT_AGE decides who needs consent to be registered or triaged.
# DOB_MAX_AGE_YEARS stops impossible dates such as 1800. NAME_MATCH_PERCENT sets how similar
# a name must be before it is suggested as an existing patient.
# ---------------------------------------------------------------------------

PATIENTS = {  # SUPERUSER_ONLY
    "ADULT_AGE": 18,
    "DOB_MAX_AGE_YEARS": 130,
    "PHONE_COUNTRY_CODE": "254",
    "SEARCH_LIMIT": 10,
    "NAME_MATCH_PERCENT": 40,
}

# Every table in the system pages with this many rows at most. Legacy standard: 30.
PAGINATION = {  # SUPERUSER_ONLY
    "PAGE_SIZE": 30,
}

# Encounter types for triage and the queue. "prepay": the consultation must be paid before the doctor can call
# the patient. Emergency and resuscitation are never held at the till.
ENCOUNTER_TYPES = {
    "ROUTINE": {"label": "Routine", "prepay": True, "priority": 1},
    "PREGNANCY_CHECKUP": {"label": "Pregnancy checkup", "prepay": True, "priority": 1},
    "EMERGENCY": {"label": "Emergency", "prepay": False, "priority": 2},
    "RESUSCITATION": {"label": "Resuscitation", "prepay": False, "priority": 3},
    "MATERNITY": {"label": "Maternity", "prepay": False, "priority": 2},
}

# Queue order: the highest number is called first, then the earliest arrival.
QUEUE_PRIORITIES = {1: "Routine", 2: "Urgent", 3: "Resuscitation"}

# Vital signs taken at triage. field: (label, lowest, highest, required, decimal places)
TRIAGE_VITALS = {
    "temperature_c": ("Temperature (°C)", 30, 44, True, 1),
    "pulse_bpm": ("Pulse (beats per minute)", 20, 260, True, 0),
    "systolic_mmhg": ("Systolic blood pressure (mmHg)", 40, 260, True, 0),
    "diastolic_mmhg": ("Diastolic blood pressure (mmHg)", 20, 200, True, 0),
    "respiratory_rate": ("Respiratory rate (per minute)", 4, 80, True, 0),
    "spo2_percent": ("Oxygen saturation (%)", 40, 100, True, 0),
    "weight_kg": ("Weight (kg)", 0.5, 400, False, 2),
}

PATIENT_SEXES = {"M": "Male", "F": "Female"}
PATIENT_IDENTIFIER_KINDS = {
    "NATIONAL_ID": "National ID",
    "BIRTH_CERTIFICATE": "Birth certificate number",
    "PASSPORT": "Passport",
    "OTHER": "Other",
}
PATIENT_STATUSES = {
    "ACTIVE": "Active",
    "DEACTIVATED": "Deactivated",
    "VOIDED": "Voided (admin only)",
    "MERGED": "Merged into another record",
}
CONSENT_RELATIONSHIPS = {
    "MOTHER": "Mother",
    "FATHER": "Father",
    "GUARDIAN": "Guardian",
    "SPOUSE": "Spouse",
    "OTHER": "Other",
}
CONSENT_STATUSES = {"GIVEN": "Given", "WITHDRAWN": "Withdrawn"}
ALLERGY_CATEGORIES = {
    "DRUG": "Drug",
    "FOOD": "Food",
    "ENVIRONMENT": "Environment",
    "OTHER": "Other",
}
ALLERGY_SEVERITIES = {"MILD": "Mild", "MODERATE": "Moderate", "SEVERE": "Severe"}
ALLERGY_STATUSES = {
    "ACTIVE": "Active",
    "RESOLVED": "Resolved",
    "RULED_OUT": "Ruled out",
}
CHANGE_STATUSES = {"PENDING": "Waiting", "APPROVED": "Approved", "REJECTED": "Rejected"}

# ---------------------------------------------------------------------------
# Passwords. Applied by the password validators in hospital_system/settings.py.
# ---------------------------------------------------------------------------

PASSWORD = {  # SUPERUSER_ONLY
    "min_length": 12,
}

# ---------------------------------------------------------------------------
# Scheduled jobs (cron). Times are in the site time zone (Africa/Nairobi).
# Interval jobs use "every_minutes"; the rest use hour/minute or a weekday.
# ---------------------------------------------------------------------------

SCHEDULE = {  # SUPERUSER_ONLY
    "close_overdue_shifts": {"every_minutes": 5},
    "unpaid_charge_alerts": {"every_minutes": 60},
    "triage_long_waits": {"every_minutes": 5},
    "radiology_unreported_alerts": {"every_minutes": 15},
    "registration_window_check": {"hour": 0, "minute": 10},
    "post_bed_days": {"hour": 0, "minute": 5},
    "shift_summary_digest": {"hour": 7, "minute": 0},
    "pending_registrations_digest": {"hour": 8, "minute": 0},
    "daily_db_backup": {"hour": 2, "minute": 0},
    "weekly_job_log_cleanup": {"day_of_week": "mon", "hour": 0, "minute": 0},
    "job_log_max_age_days": 7,
    "backup_keep": 14,
}

# ---------------------------------------------------------------------------
# Editable settings. Read by the settings page and the writer in rules/writer.py.
# "editable_by": "admin" means admins and superusers; "superuser" means superusers only.
# Each field: type (int, bool, choice, email, str), label, and limits where they apply.
# ---------------------------------------------------------------------------

EDITABLE = {
    "PATIENTS": {
        "editable_by": "superuser",
        "label": "Patients",
        "fields": {
            "ADULT_AGE": {
                "label": "Adult from age (years)",
                "type": "int",
                "min": 16,
                "max": 25,
            },
            "DOB_MAX_AGE_YEARS": {
                "label": "Oldest accepted date of birth (years ago)",
                "type": "int",
                "min": 60,
                "max": 150,
            },
            "PHONE_COUNTRY_CODE": {
                "label": "Default phone country code (digits only)",
                "type": "str",
                "max_length": 4,
            },
            "SEARCH_LIMIT": {
                "label": "Matches shown at once",
                "type": "int",
                "min": 3,
                "max": 50,
            },
            "NAME_MATCH_PERCENT": {
                "label": "Name similarity needed to suggest a match (%)",
                "type": "int",
                "min": 10,
                "max": 90,
            },
        },
    },
    "PAGINATION": {
        "editable_by": "superuser",
        "label": "Tables",
        "fields": {
            "PAGE_SIZE": {
                "label": "Rows per page (never more than 30)",
                "type": "int",
                "min": 5,
                "max": 30,
            },
        },
    },
    "VERIFICATION": {
        "editable_by": "admin",
        "label": "Result verification",
        "fields": {
            "lab_second_verifier": {
                "label": "Lab results need a second verifier",
                "help": "Off: one person may enter and verify a result.",
                "type": "bool",
            },
            "radiology_second_verifier": {
                "label": "Radiology reports need a second radiologist",
                "help": "Off: one radiologist may report and verify.",
                "type": "bool",
            },
        },
    },
    "CHECKER": {
        "editable_by": "admin",
        "label": "Maker-checker",
        "fields": {
            "self_approval_allowed": {
                "label": "Let the requester approve their own request",
                "help": "Applies to refunds, refund payouts, stock changes, name corrections and death records. "
                        "Off: a different person must approve and pay out.",
                "type": "bool",
            },
        },
    },
    "SHIFT": {
        "editable_by": "admin",
        "label": "Shifts and clocking",
        "fields": {
            "max_hours": {
                "label": "Maximum shift length (hours)",
                "type": "int",
                "min": 1,
                "max": 24,
            },
            "min_rest_hours": {
                "label": "Minimum rest, clock-out to clock-in (hours)",
                "type": "int",
                "min": 0,
                "max": 24,
            },
            "standard_hours": {
                "label": "Standard shift length before overtime (hours)",
                "type": "int",
                "min": 1,
                "max": 15,
            },
            "max_locations_at_once": {
                "label": "Locations held at once",
                "type": "int",
                "min": 1,
                "max": 5,
            },
        },
    },
    "REGISTRATION": {
        "editable_by": "superuser",
        "label": "Staff registration",
        "fields": {
            "open": {"label": "Registration open", "type": "bool"},
            "auto_close_hours": {
                "label": "Closes automatically after (hours)",
                "type": "int",
                "min": 1,
                "max": 720,
            },
        },
    },
    "EMAIL": {
        "editable_by": "superuser",
        "label": "Email",
        "fields": {
            "mode": {
                "label": "Delivery mode",
                "type": "choice",
                "choices": ["console", "smtp"],
            },
            "username": {
                "label": "Sign-in address (Google account)",
                "type": "str",
                "max_length": 254,
                "blank": True,
            },
            "relay_host": {
                "label": "Relay host (needed for smtp)",
                "type": "str",
                "max_length": 255,
                "blank": True,
            },
            "relay_port": {
                "label": "Relay port",
                "type": "int",
                "min": 1,
                "max": 65535,
            },
            "from_address": {
                "label": "From address (blank uses the sign-in address)",
                "type": "str",
                "max_length": 254,
                "blank": True,
            },
            "otp_minutes": {
                "label": "Sign-in code valid for (minutes)",
                "type": "int",
                "min": 1,
                "max": 60,
            },
        },
    },
    "PASSWORD": {
        "editable_by": "superuser",
        "label": "Passwords",
        "fields": {
            "min_length": {
                "label": "Minimum password length",
                "type": "int",
                "min": 8,
                "max": 128,
            },
        },
    },
    "SCHEDULE": {
        "editable_by": "superuser",
        "label": "Scheduled jobs",
        "fields": {
            "job_log_max_age_days": {
                "label": "Keep job logs for (days)",
                "type": "int",
                "min": 1,
                "max": 365,
            },
            "backup_keep": {
                "label": "Database backups to keep",
                "type": "int",
                "min": 1,
                "max": 365,
            },
        },
    },
}

# Sections that only a superuser may change. Shown with a badge on the read-only rules page.
SUPERUSER_ONLY_SECTIONS = [
    "REGISTRATION",
    "EMAIL",
    "ADMIN_CREATION",
    "PASSWORD",
    "SCHEDULE",
    "PATIENTS",
    "PAGINATION",
]

# ---------------------------------------------------------------------------
# Charts. Every feature that has a model declares at least one chart here.
# The chart ids must have an implementation in dashboards/charts.py.
# ---------------------------------------------------------------------------

CHART_DECLARATIONS = {
    "pharmacy.Medicine": ["medicines_by_form"],
    "pharmacy.Prescription": ["prescriptions_by_status"],
    "pharmacy.Dispense": ["dispensed_per_day"],
    "pharmacy.StockBatch": ["stock_expiry_status", "stock_value_by_medicine"],
    "pharmacy.StockAdjustment": ["stock_adjustments_by_status"],
    "pharmacy.StockMovement": ["stock_movements_by_kind"],
    "pharmacy.SerialUnit": ["serials_by_status"],
    "radiology.ImagingProcedure": [
        "procedures_by_modality",
        "imaging_by_status",
        "imaging_per_day",
    ],
    "radiology.ImagingStudy": ["imaging_per_day"],
    "radiology.ImagingOrder": [
        "backlog_by_modality",
        "cancellations_by_modality",
        "turnaround_hours_by_modality",
    ],
    "radiology.ImagingReport": ["reports_by_critical"],
    "wards.Ward": ["occupancy_by_ward"],
    "wards.Bed": ["bed_status"],
    "wards.BedStatusLog": ["bed_changes_per_day"],
    "wards.Admission": ["admissions_per_day", "admissions_by_type"],
    "wards.Transfer": ["transfers_per_day"],
    "maternity.Pregnancy": ["pregnancies_by_status"],
    "maternity.ANCVisit": ["anc_visits_per_month"],
    "maternity.Delivery": [
        "deliveries_by_type",
        "births_today",
        "deliveries_per_week",
        "caesarean_rate",
    ],
    "maternity.Newborn": ["newborns_by_sex", "birth_weight_bands"],
    "maternity.LabourStay": ["labour_occupancy"],
    "maternity.NameCorrection": ["name_corrections_by_status"],
    "maternity.Vaccination": ["vaccinations_status"],
    "surgery.TheatreStockItem": ["stock_on_hand_by_item"],
    "surgery.TheatreStockBatch": ["batches_expiring"],
    "surgery.TheatreStockMovement": ["stock_use_by_item"],
    "lab.LabOrder": ["lab_orders_by_status", "lab_orders_per_day"],
    "nursing.Observation": ["observations_per_day"],
    "nursing.Administration": ["administrations_by_outcome"],
    "surgery.Theatre": ["cases_by_theatre"],
    "surgery.SurgicalProcedure": ["procedures_booked"],
    "surgery.SurgicalCase": [
        "cases_by_status",
        "cases_per_day",
        "cancellations_by_reason",
        "cases_by_surgeon",
    ],
    "surgery.TheatreRecord": ["complications_by_flag"],
    "surgery.SurgicalComplication": ["complications_by_kind"],
    "surgery.SurgicalConsent": ["consents_per_week"],
    "surgery.SurgicalTeamMember": ["team_roles"],
    "surgery.AnaestheticEvent": ["anaesthetic_events_per_day"],
    "surgery.RecoveryObservation": ["pain_scores"],
    "surgery.SurgicalSignOff": ["signoffs_by_role"],
    "claims.ClaimRecord": ["claims_by_status", "claimed_vs_approved"],
    "wards.BedType": ["bed_types_occupancy"],
    "wards.BedDay": ["bed_days_per_day"],
    "lab.LabResult": ["lab_flags_by_kind"],
    "lab.TestCatalogue": ["tests_by_specimen"],
    "staff.User": ["staff_by_role"],
    "staff.Department": ["staff_by_department"],
    "staff.EmployeeIdCounter": ["employee_ids_by_role_code"],
    "staff.StaffMember": ["staff_by_role", "staff_by_department"],
    "staff.StaffDocument": ["staff_documents_by_kind"],
    "staff.RoleAssignment": ["roles_over_time"],
    "staff.RegistrationRequest": ["registrations_by_status"],
    "clocking.Site": ["coverage_by_site"],
    "clocking.Level": ["coverage_by_level"],
    "clocking.Location": ["coverage_by_location"],
    "clocking.ShiftSession": [
        "hours_per_day",
        "sessions_by_status",
        "hours_by_role",
        "overtime_by_role",
    ],
    "clocking.LocationStay": ["stays_per_location"],
    "clocking.CapacityFlag": ["flags_per_location"],
    "core.AuditEvent": ["audit_by_action"],
    "patients.Patient": [
        "patients_registered_per_day",
        "patients_by_sex",
        "patients_by_age_band",
        "patients_adult_minor",
        "patients_identifier_coverage",
        "patients_contact_coverage",
        "patients_by_status",
        "consents_by_status",
        "duplicates_by_status",
        "death_requests_by_status",
        "deaths_per_month",
        "allergies_by_severity",
        "allergies_by_status",
    ],
    "patients.PatientProfile": ["patients_by_sex", "patients_by_age_band"],
    "patients.PatientIdentifier": ["patients_identifier_coverage"],
    "patients.PatientContact": ["patients_contact_coverage"],
    "patients.PatientStatusChange": ["patients_by_status"],
    "patients.PatientConsent": ["consents_by_status"],
    "patients.PatientChangeRequest": ["death_requests_by_status"],
    "patients.PatientDeath": ["deaths_per_month"],
    "patients.PossibleDuplicate": ["duplicates_by_status"],
    "patients.PatientAllergy": ["allergies_by_severity"],
    "patients.PatientAllergyStatus": ["allergies_by_status"],
    "triage.Encounter": ["encounters_by_type", "encounters_per_day", "prepay_status"],
    "triage.TriageVitals": ["triage_recorded_per_day"],
    "triage.QueueEntry": ["queue_by_priority", "queue_by_status"],
    "billing.ConsultationFee": ["price_changes_per_month"],
    "billing.Charge": ["charges_by_status", "billed_by_service"],
    "billing.Payment": ["payments_by_method", "payments_per_day"],
    "billing.Refund": ["refunds_per_month"],
    "billing.BillingAccount": ["aged_debtors"],
    "billing.PaymentAllocation": ["revenue_by_service"],
    "billing.Discount": ["discounts_per_month"],
    "billing.RefundRequest": ["refund_requests_by_status"],
    "doctors_portal.ClinicalNote": ["consultation_notes_per_day"],
    "doctors_portal.ClinicalNoteAddendum": ["consultation_notes_per_day"],
    "doctors_portal.Referral": ["referrals_per_day"],
}


# Audit action prefixes that count as configuration changes on the administration hub changelog.
CHANGELOG_PREFIXES = (
    "billing.price",
    "surgery.procedure",
    "surgery.stock_item",
    "maternity.price",
    "maternity.labour_bed",
    "pharmacy.medicine",
    "pharmacy.catalogue",
    "ward.",
    "bed.",
    "lab.catalogue",
    "radiology.catalogue",
    "staff.",
    "clocking.location",
    "rules.",
    "core.setting",
)
