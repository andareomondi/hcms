from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from dashboards.views import _chart_data, _layout
import rules
from rules import Cap
from staff.decorators import capability_required
from staff.permissions import has_capability

from core.audit import log_action
from core.pagination import keep_query, paginate

from . import services as s
from .forms import (RelationshipForm, AllergyForm, AllergyStatusForm, ConsentForm, DeathForm, DuplicateReviewForm, IdentifierForm,
                    PhoneForm, ProfileForm, ReasonForm, RegisterForm, StatusForm)
from .models import Patient, PatientAllergy, PatientChangeRequest, PatientDeath, PossibleDuplicate

PATIENT_LAYOUT = [("Patients", [
    "patients_registered_per_day", "patients_by_sex", "patients_by_age_band", "patients_adult_minor",
    "patients_identifier_coverage", "patients_contact_coverage", "patients_by_status", "consents_by_status",
    "duplicates_by_status", "death_requests_by_status", "deaths_per_month", "allergies_by_severity",
    "allergies_by_status"])]


def _fail(request, exc):
    for message in getattr(exc, "messages", [str(exc)]):
        messages.error(request, message)


@capability_required(Cap.PATIENT_VIEW)
def home(request):
    """
    The registry. One search box matches every column as you type; with no words, every patient is listed.
    htmx asks only for the results table, so the box keeps its focus while the list changes.
    """
    query = request.GET.get("q", "").strip()
    rows = paginate(request, s.search_patients(request.user, query))
    rows.object_list = [s.registry_row(p) for p in rows.object_list]
    context = {"rows": rows, "query": query, "keep": keep_query(request),
               "can_register": has_capability(request.user, Cap.PATIENT_REGISTER),
               "can_open_visit": has_capability(request.user, Cap.ENCOUNTER_OPEN)}
    template = "patients/_results.html" if request.headers.get("HX-Request") else "patients/home.html"
    return render(request, template, context)


@capability_required(Cap.PATIENT_REGISTER)
def register(request):
    candidates = None
    if request.method == "POST":
        form = RegisterForm(request.POST)
        if form.is_valid():
            d = form.cleaned_data
            identifiers = [("NATIONAL_ID", d["national_id"]), ("BIRTH_CERTIFICATE", d["birth_certificate"]),
                           ("PASSPORT", d["passport"])]
            consent = {"given_by_name": d["consent_name"], "relationship": d["consent_relationship"],
                       "identification": d["consent_identification"]}
            try:
                patient = s.create_patient(
                    request.user, first_name=d["first_name"], last_name=d["last_name"], sex=d["sex"],
                    date_of_birth=d["date_of_birth"], identifiers=identifiers, phone=d["phone"],
                    consent=consent, override=d["override"], override_reason=d["override_reason"])
                messages.success(request, f"Registered {patient.hospital_number}.")
                return redirect("patients:detail", pk=patient.pk)
            except s.DuplicateFound as found:
                candidates = found.candidates
                messages.warning(request, "This person may already be registered. Check the match below, "
                                          "or tick 'This is not them' and give a reason.")
            except ValidationError as exc:
                _fail(request, exc)
    else:
        form = RegisterForm()
    return render(request, "patients/register.html", {"form": form, "candidates": candidates})


@require_GET
@capability_required(Cap.PATIENT_REGISTER)
def match(request):
    """Live matching for the registration form. Returns JSON, never creates anything."""
    q = request.GET
    try:
        dob = date.fromisoformat(q["dob"]) if q.get("dob") else None
    except ValueError:
        dob = None
    candidates = s.find_candidates(
        first_name=q.get("first_name", ""), last_name=q.get("last_name", ""), date_of_birth=dob,
        identifiers=[("NATIONAL_ID", q.get("national_id", "")), ("BIRTH_CERTIFICATE", q.get("birth_certificate", "")),
                     ("PASSPORT", q.get("passport", ""))],
        phone=q.get("phone", ""), user=request.user)
    return JsonResponse({"candidates": candidates})


@capability_required(Cap.PATIENT_VIEW)
def detail(request, pk):
    patient = get_object_or_404(Patient, pk=pk)
    status = s.current_status(patient)
    if status == "VOIDED" and not s.can_see_voided(request.user):
        raise Http404
    profile = s.current_profile(patient)
    user = request.user
    allergies = paginate(request, patient.allergies.order_by("-recorded_at"), "allergies_page")
    allergies.object_list = [(a, s.allergy_status(a)) for a in allergies.object_list]
    caps = {
        "register": has_capability(user, Cap.PATIENT_REGISTER),
        "correct": has_capability(user, Cap.PATIENT_CORRECT),
        "void": has_capability(user, Cap.PATIENT_VOID),
        "allergy": has_capability(user, Cap.ALLERGY_RECORD),
        "death_request": has_capability(user, Cap.DEATH_REQUEST),
    }
    pending_death = patient.change_requests.filter(change_type="DEATH", status="PENDING").first()
    ctx = {
        "patient": patient, "profile": profile, "status": status, "caps": caps,
        "versions": paginate(request, patient.profiles.order_by("-changed_at"), "versions_page"),
        "identifiers": paginate(request, s.current_identifiers(patient).order_by("kind"), "identifiers_page"),
        "contacts": paginate(request, s.current_contacts(patient).order_by("-changed_at"), "contacts_page"),
        "consents": paginate(request, patient.consents.order_by("-recorded_at"), "consents_page"),
        "consent_current": s.has_current_consent(patient),
        "minor": bool(profile and s.is_minor(profile.date_of_birth)),
        "allergies": allergies,
        "death": PatientDeath.objects.filter(patient=patient).first(),
        "pending_death": pending_death,
        "status_changes": paginate(request, patient.status_changes.order_by("-changed_at"), "status_page"),
        "keep": keep_query(request),
        "active_allergies": [a for a in patient.allergies.all() if s.allergy_status(a) == "ACTIVE"],
        "age": s.age_on(profile.date_of_birth) if profile else None,
        "can_open_visit": has_capability(user, Cap.ENCOUNTER_OPEN),
        "status_form": StatusForm(can_void=caps["void"]),
        "sexes": list(rules.catalogue("PATIENT_SEXES").items()),
        "identifier_kinds": list(rules.catalogue("PATIENT_IDENTIFIER_KINDS").items()),
        "allergen_options": s.allergen_options(),
        "relationships": list(rules.catalogue("CONSENT_RELATIONSHIPS").items()),
        "allergy_categories": list(rules.catalogue("ALLERGY_CATEGORIES").items()),
        "allergy_severities": list(rules.catalogue("ALLERGY_SEVERITIES").items()),
        "allergy_statuses": list(rules.catalogue("ALLERGY_STATUSES").items()),
        "status_options": [o for o in rules.catalogue("PATIENT_STATUSES").items()
                           if caps["void"] or o[0] != "VOIDED"],
    }
    from .models import PatientMerge
    ctx["merged_into"] = PatientMerge.objects.filter(duplicate=patient).select_related("survivor").first()
    return render(request, "patients/detail.html", ctx)


@require_POST
@capability_required(Cap.PATIENT_VIEW)
def reveal_national_id(request, pk):
    """Shows the full national ID after an explicit click. Each reveal is audited, and nothing else shows it in full."""
    from django.http import HttpResponse
    from django.utils.html import format_html
    patient = get_object_or_404(Patient, pk=pk)
    if s.current_status(patient) == "VOIDED" and not s.can_see_voided(request.user):
        raise Http404
    row = s.current_identifiers(patient).filter(kind="NATIONAL_ID").first()
    if row is None:
        raise Http404
    log_action(request.user, "patient.national_id_revealed", patient, {"identifier_id": str(row.pk)})
    return HttpResponse(format_html('<span class="font-mono text-xs">{}</span>', row.shown))


ACTIONS = {
    "correct_profile": (ProfileForm, lambda u, p, d, post: s.correct_profile(
        u, p, first_name=d["first_name"], last_name=d["last_name"], sex=d["sex"],
        date_of_birth=d["date_of_birth"], reason=d["reason"])),
    "correct_identifier": (IdentifierForm, lambda u, p, d, post: s.correct_identifier(
        u, p, kind=d["kind"], value=d["value"], reason=d["reason"])),
    "correct_phone": (PhoneForm, lambda u, p, d, post: s.correct_phone(u, p, value=d["value"], reason=d["reason"])),
    "set_status": (StatusForm, lambda u, p, d, post: s.set_status(u, p, d["status"], d["reason"])),
    "add_allergy": (AllergyForm, lambda u, p, d, post: s.record_allergy(
        u, p, substance=d["substance"], category=d["category"], severity=d["severity"], reaction=d["reaction"])),
    "allergy_status": (AllergyStatusForm, lambda u, p, d, post: s.change_allergy_status(
        u, PatientAllergy.objects.get(pk=d["allergy_id"], patient=p), d["status"], d["reason"])),
    "record_consent": (ConsentForm, lambda u, p, d, post: s.record_consent(u, p, d)),
    "withdraw_consent": (ReasonForm, lambda u, p, d, post: s.withdraw_consent(u, p, d["reason"])),
    "request_death": (DeathForm, lambda u, p, d, post: s.request_death(
        u, p, deceased_on=d["deceased_on"], place=d["place"], cause=d["cause"])),
}


@require_POST
@capability_required(Cap.PATIENT_VIEW)
def detail_action(request, pk):
    patient = get_object_or_404(Patient, pk=pk)
    name = request.POST.get("action", "")
    if name not in ACTIONS:
        raise Http404
    form_class, handler = ACTIONS[name]
    kwargs = {"can_void": True} if name == "set_status" and has_capability(request.user, Cap.PATIENT_VOID) else {}
    form = form_class(request.POST, **kwargs) if kwargs else form_class(request.POST)
    if form.is_valid():
        try:
            handler(request.user, patient, form.cleaned_data, request.POST)
            messages.success(request, "Saved. The earlier version is kept in the history.")
        except ValidationError as exc:
            _fail(request, exc)
    else:
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, error)
    return redirect("patients:detail", pk=patient.pk)


@capability_required(Cap.PATIENT_CORRECT)
def manage(request):
    """Administration: list every record, including voided ones. There is no delete."""
    q = request.GET.get("q", "").strip()
    qs = Patient.objects.all()
    if q:
        qs = qs.filter(Q(hospital_number__icontains=q) | Q(profiles__first_name__icontains=q)
                       | Q(profiles__last_name__icontains=q)).distinct()
    rows = paginate(request, qs.order_by("hospital_number"))
    rows.object_list = [s.registry_row(p) for p in rows.object_list]
    return render(request, "patients/manage.html", {"rows": rows, "q": q, "keep": keep_query(request)})


@login_required(login_url="staff:login")
def approvals(request):
    can_death = has_capability(request.user, Cap.DEATH_APPROVE)
    can_dup = has_capability(request.user, Cap.PATIENT_CORRECT)
    if not (can_death or can_dup):
        raise PermissionDenied
    deaths = paginate(request, PatientChangeRequest.objects.filter(change_type="DEATH", status="PENDING")
                      .select_related("patient", "requested_by").order_by("requested_at"), "deaths_page") if can_death else []
    duplicates = paginate(request, PossibleDuplicate.objects.filter(status="OPEN").select_related("patient")
                          .order_by("raised_at"), "dups_page") if can_dup else []
    # Show the hospital numbers of the records each duplicate was raised against.
    if can_dup:
        duplicates.object_list = list(duplicates.object_list)
        candidate_ids = {c for d in duplicates.object_list for c in d.candidate_ids}
        numbers = {str(p.pk): p.hospital_number for p in Patient.objects.filter(pk__in=candidate_ids)}
        for d in duplicates.object_list:
            d.candidate_numbers = [numbers.get(c, "Unknown record") for c in d.candidate_ids]
    # Approval history: who asked, when, who decided, when, and the outcome.
    death_history = paginate(request, PatientChangeRequest.objects.filter(change_type="DEATH")
                             .exclude(status="PENDING").select_related("patient", "requested_by", "decided_by")
                             .order_by("-decided_at"), "deaths_hist_page") if can_death else []
    dup_history = paginate(request, PossibleDuplicate.objects.exclude(status="OPEN")
                           .select_related("patient", "raised_by", "reviewed_by")
                           .order_by("-reviewed_at"), "dups_hist_page") if can_dup else []
    history_count = (death_history.paginator.count if can_death else 0) + (
        dup_history.paginator.count if can_dup else 0)
    return render(request, "patients/approvals.html", {
        "deaths": deaths, "duplicates": duplicates, "can_death": can_death, "can_dup": can_dup,
        "death_history": death_history, "dup_history": dup_history, "history_count": history_count,
        "duplicate_form": DuplicateReviewForm(), "keep": keep_query(request)})


@require_POST
@capability_required(Cap.DEATH_APPROVE)
def decide_death(request, pk):
    change = get_object_or_404(PatientChangeRequest, pk=pk, change_type="DEATH")
    approve = request.POST.get("decision") == "approve"
    try:
        s.decide_death(request.user, change, approve=approve, reason=request.POST.get("reason", ""))
        messages.success(request, "Death record approved." if approve else "Death record not accepted and kept.")
    except (ValidationError, PermissionDenied) as exc:
        if isinstance(exc, PermissionDenied):
            messages.error(request, "You cannot approve a record you requested yourself.")
        else:
            _fail(request, exc)
    return redirect("patients:approvals")


@require_POST
@capability_required(Cap.PATIENT_CORRECT)
def resolve_duplicate(request, pk):
    dup = get_object_or_404(PossibleDuplicate, pk=pk)
    survivor_number = (request.POST.get("merge_into") or "").strip()
    if survivor_number:
        survivor = Patient.objects.filter(hospital_number=survivor_number).first()
        if not survivor:
            messages.error(request, "No record has that hospital number.")
            return redirect("patients:approvals")
        try:
            s.merge_patients(request.user, dup.patient, survivor, request.POST.get("note", ""))
            dup.status = "RESOLVED"
            dup.reviewed_by = request.user
            dup.reviewed_at = timezone.now()
            dup.review_note = f"Merged into {survivor.hospital_number}"
            dup.save()
            messages.success(request, f"{dup.patient.hospital_number} merged into {survivor.hospital_number}.")
        except ValidationError as exc:
            _fail(request, exc)
        return redirect("patients:approvals")
    form = DuplicateReviewForm(request.POST)
    if form.is_valid():
        try:
            s.resolve_duplicate(request.user, dup, form.cleaned_data["note"])
            messages.success(request, "Review recorded.")
        except ValidationError as exc:
            _fail(request, exc)
    else:
        messages.error(request, "Write what you decided.")
    return redirect("patients:approvals")


@capability_required(Cap.PATIENT_VIEW)
def overview(request):
    data = _chart_data(PATIENT_LAYOUT, None)
    return render(request, "patients/overview.html", {"chart_data": data, "layout": _layout(PATIENT_LAYOUT, data)})


def _any_cap(user, *caps):
    return any(has_capability(user, cap) for cap in caps)


def record_sections(user):
    """
    Which parts of the patient record this user may see. Doctors and admins hold the full-record capability and see
    everything. Everyone else sees only their own department's part. Notes stay with doctors.
    """
    full = has_capability(user, Cap.FULL_RECORD)

    def can(*caps):
        return full or _any_cap(user, *caps)
    return {
        "vitals": can(Cap.CLINICAL_CONSULT, Cap.NURSE_ADMINISTER, Cap.TRIAGE_RECORD),
        "notes": can(Cap.CLINICAL_CONSULT),
        "pharmacy": can(Cap.PHARMACY_DISPENSE, Cap.PHARMACY_STOCK),
        "radiology": can(Cap.RADIOLOGY_REPORT, Cap.RADIOLOGY_PERFORM, Cap.RADIOLOGY_VERIFY),
        "lab": can(Cap.LAB_COLLECT, Cap.LAB_RECEIVE, Cap.LAB_ENTER_RESULT, Cap.LAB_VERIFY),
        "finance": can(Cap.BILLING_POST, Cap.BILLING_PAY, Cap.BILLING_REFUND),
    }


def _shown_sections(user):
    return sorted(key for key, shown in record_sections(user).items() if shown)


def _record_context(request, pk):
    from decimal import Decimal

    from django.utils import timezone

    from billing import services as billing
    from billing.models import Payment, RefundRequest
    from lab.models import LabOrder
    from pharmacy.models import Prescription
    from radiology import services as rd
    from radiology.models import ImagingOrder
    from triage.models import Encounter, TriageVitals
    from wards.models import Admission

    patient = get_object_or_404(Patient, pk=pk)
    status = s.current_status(patient)
    if status == "VOIDED" and not s.can_see_voided(request.user):
        raise Http404
    show = record_sections(request.user)
    visits = []
    for enc in Encounter.objects.filter(patient=patient).order_by("opened_at"):
        scans = list(ImagingOrder.objects.filter(encounter=enc).select_related("procedure")
                     .prefetch_related("studies", "reports__reported_by").order_by("ordered_at"))
        for scan in scans:
            scan.latest_report = scan.reports.order_by("-version").first()
            scan.study_list = [
                {"study": st, "viewable": rd.can_view_study(request.user, st),
                 "is_pdf": (st.original_name or "").lower().endswith(".pdf")}
                for st in scan.studies.order_by("recorded_at")
            ]
        labs = list(LabOrder.objects.filter(encounter=enc, status="RELEASED").select_related("test", "released_by")
                    .order_by("ordered_at"))
        for lab in labs:
            lab.latest_result = lab.results.order_by("-version").first()
        visits.append({
            "enc": enc,
            "type_label": rules.encounter_types().get(enc.encounter_type, {}).get("label", enc.encounter_type),
            "admissions": Admission.objects.filter(encounter=enc).select_related("bed__ward").order_by("admitted_at"),
            "vitals": TriageVitals.objects.filter(encounter=enc).select_related("recorded_by").order_by("recorded_at"),
            "notes": enc.clinical_notes.select_related("author").prefetch_related("addenda__author").order_by("created_at"),
            "prescriptions": Prescription.objects.filter(encounter=enc).select_related("medicine")
                .prefetch_related("dispenses__dispensed_by", "administrations__recorded_by").order_by("prescribed_at"),
            "scans": scans, "labs": labs,
            "charges": enc.charges.order_by("created_at"),
            "payments": Payment.objects.filter(encounter=enc).select_related("recorded_by").order_by("recorded_at"),
            "refunds": RefundRequest.objects.filter(encounter=enc).select_related("paid_by").order_by("requested_at"),
            "billed": billing.billed(enc), "paid": billing.paid(enc), "balance": billing.balance(enc),
        })
    profile = s.current_profile(patient)
    contacts = s.current_contacts(patient)
    phone = next((c.value for c in contacts if c.kind == "PHONE"), "")
    allergies = [{"a": a, "status": s.allergy_status(a)} for a in patient.allergies.order_by("recorded_at")]
    total_billed = sum((v["billed"] for v in visits), Decimal("0"))
    total_paid = sum((v["paid"] for v in visits), Decimal("0"))
    total_owed = sum((v["balance"] for v in visits if v["balance"] > 0), Decimal("0"))
    return {
        "patient": patient, "status": status, "profile": profile, "phone": phone,
        "sex_label": {"F": "Female", "M": "Male"}.get(profile.sex, "Unknown") if profile else "Unknown",
        "national_id_recorded": s.current_identifiers(patient).filter(kind="NATIONAL_ID").exists(),
        "registered": patient.created_at, "show": show, "allergies": allergies, "visits": visits,
        "finance_totals": {"total": total_billed, "paid": total_paid, "outstanding": total_owed} if show["finance"] else None,
        "relationships": patient.relationships.all(), "relationship_form": RelationshipForm(), "perms_add_relationship": has_capability(request.user, Cap.PATIENT_REGISTER),
        "printed_by": request.user.get_full_name() or request.user.email, "printed_at": timezone.now(),
    }


@capability_required(Cap.PATIENT_VIEW)
def patient_file(request, pk):
    """
    The patient file, laid out as the legacy clinical record. Sections follow record_sections().
    """
    patient = get_object_or_404(Patient, pk=pk)
    log_action(request.user, "patient.file_viewed", patient, {"sections": _shown_sections(request.user)})
    return render(request, "patients/file.html", {**_record_context(request, pk), "printing": False})


@capability_required(Cap.RECORD_PRINT)
def print_file(request, pk):
    """The same record as the file page, printed. Sections follow record_sections(), so nothing extra is printed."""
    patient = get_object_or_404(Patient, pk=pk)
    log_action(request.user, "patient.record_printed", patient, {"sections": _shown_sections(request.user)})
    return render(request, "patients/file.html", {**_record_context(request, pk), "printing": True})


@require_POST
@capability_required(Cap.PATIENT_REGISTER)
def add_relationship(request, pk):
    patient = get_object_or_404(Patient, pk=pk)
    form = RelationshipForm(request.POST)
    if form.is_valid():
        try:
            s.add_relationship(request.user, patient, form.cleaned_data["full_name"], form.cleaned_data["relation"],
                               form.cleaned_data["phone"], form.cleaned_data["next_of_kin"])
            messages.success(request, "Relationship recorded.")
        except ValidationError as exc:
            _fail(request, exc)
    else:
        messages.error(request, "Check the name and relation.")
    return redirect("patients:file", pk=patient.pk)
