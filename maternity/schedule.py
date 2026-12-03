"""
Childhood vaccination schedule, ported from the legacy hospital_cms app.

VERIFY against the current national immunisation schedule before use. The hospital must confirm the vaccine
list, the weeks after birth and the routes with the national programme; this file is not an authority.
No reminders are sent to families (spec: no newborn vaccination reminders).
"""
GRACE_WEEKS = 2

# (code, name, weeks after birth, route)
SCHEDULE = [
    ("BCG", "BCG", 0, "Intradermal"),
    ("OPV0", "Polio (oral) dose 0", 0, "Oral"),
    ("HEPB0", "Hepatitis B birth dose", 0, "Intramuscular"),
    ("OPV1", "Polio (oral) dose 1", 6, "Oral"),
    ("PENTA1", "Pentavalent dose 1", 6, "Intramuscular"),
    ("PCV1", "Pneumococcal dose 1", 6, "Intramuscular"),
    ("ROTA1", "Rotavirus dose 1", 6, "Oral"),
    ("OPV2", "Polio (oral) dose 2", 10, "Oral"),
    ("PENTA2", "Pentavalent dose 2", 10, "Intramuscular"),
    ("PCV2", "Pneumococcal dose 2", 10, "Intramuscular"),
    ("ROTA2", "Rotavirus dose 2", 10, "Oral"),
    ("OPV3", "Polio (oral) dose 3", 14, "Oral"),
    ("PENTA3", "Pentavalent dose 3", 14, "Intramuscular"),
    ("PCV3", "Pneumococcal dose 3", 14, "Intramuscular"),
    ("IPV", "Polio (injectable)", 14, "Intramuscular"),
    ("MEASLES", "Measles", 36, "Subcutaneous"),
]


def schedule_for(birth_date):
    """Due dates for one child. Returns (code, name, route, due_date) rows."""
    from datetime import timedelta
    return [(code, name, route, birth_date + timedelta(weeks=weeks)) for code, name, weeks, route in SCHEDULE]
