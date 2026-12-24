"""
Departmental dashboards. Each one shows the charts for one department, using the same chart builders as the
admin dashboard, and is only reachable by someone who holds one of the department's capabilities (or an admin).
The check happens in dashboards.views.department_view, not in the template.
Charts are real data from the department's own models. Nothing here invents figures.
"""
from rules import Cap

DEPARTMENTS = {
    "billing": {
        "title": "Billing",
        "caps": [Cap.BILLING_POST, Cap.BILLING_PAY, Cap.BILLING_REFUND, Cap.BILLING_PRICES, Cap.BILLING_LEAD],
        "layout": [("Billing", ["charges_by_status", "billed_by_service", "payments_by_method", "payments_per_day",
                                "aged_debtors", "revenue_by_service", "discounts_per_month",
                                "refund_requests_by_status", "refunds_per_month", "price_changes_per_month"])],
    },
    "pharmacy": {
        "title": "Pharmacy",
        "caps": [Cap.PHARMACY_DISPENSE, Cap.PHARMACY_STOCK, Cap.PHARMACY_CATALOGUE],
        "layout": [("Pharmacy", ["medicines_by_form", "prescriptions_by_status", "dispensed_per_day",
                                 "stock_expiry_status", "stock_value_by_medicine", "stock_adjustments_by_status",
                                 "stock_movements_by_kind", "serials_by_status"])],
    },
    "radiology": {
        "title": "Radiology",
        "caps": [Cap.RADIOLOGY_PERFORM, Cap.RADIOLOGY_REPORT, Cap.RADIOLOGY_VERIFY],
        "layout": [("Radiology", ["procedures_by_modality", "imaging_by_status", "imaging_per_day",
                                  "reports_by_critical", "backlog_by_modality", "cancellations_by_modality",
                                  "turnaround_hours_by_modality"])],
    },
    "laboratory": {
        "title": "Laboratory",
        "caps": [Cap.LAB_COLLECT, Cap.LAB_RECEIVE, Cap.LAB_ENTER_RESULT, Cap.LAB_VERIFY],
        "layout": [("Laboratory", ["lab_orders_by_status", "lab_orders_per_day", "lab_flags_by_kind",
                                   "tests_by_specimen"])],
    },
    "wards": {
        "title": "Wards and beds",
        "caps": [Cap.BED_MANAGE, Cap.ADMISSION_TRANSFER, Cap.CLINICAL_ADMIT],
        "layout": [("Wards", ["occupancy_by_ward", "bed_status", "bed_changes_per_day", "admissions_per_day",
                              "admissions_by_type", "transfers_per_day", "bed_types_occupancy", "bed_days_per_day"])],
    },
    "theatre": {
        "title": "Surgery and theatre",
        "caps": [Cap.SURGERY_RECORD, Cap.SURGERY_BOOK],
        "layout": [("Theatre", ["cases_by_theatre", "procedures_booked", "cases_by_status", "cases_per_day",
                                "complications_by_kind", "cancellations_by_reason", "consents_per_week",
                                "team_roles", "anaesthetic_events_per_day", "pain_scores", "signoffs_by_role",
                                "stock_on_hand_by_item", "stock_use_by_item", "batches_expiring",
                                "cases_by_surgeon"])],
    },
    "maternity": {
        "title": "Maternity",
        "caps": [Cap.MATERNITY_RECORD],
        "layout": [("Maternity", ["pregnancies_by_status", "anc_visits_per_month", "deliveries_by_type",
                                  "newborns_by_sex", "births_today", "deliveries_per_week", "caesarean_rate",
                                  "labour_occupancy", "birth_weight_bands", "vaccinations_status",
                                  "name_corrections_by_status"])],
    },
    "nursing": {
        "title": "Nursing",
        "caps": [Cap.NURSE_ADMINISTER],
        "layout": [("Nursing", ["observations_per_day", "administrations_by_outcome"])],
    },
    "claims": {
        "title": "SHA claims",
        "caps": [Cap.CLAIM_MANAGE],
        "layout": [("Claims", ["claims_by_status", "claimed_vs_approved"])],
    },
}


def department_for(slug):
    return DEPARTMENTS.get(slug)
