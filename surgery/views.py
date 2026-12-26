"""Theatre screens. Each action calls a service."""
from django.contrib import messages
from django.utils import timezone
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from core.pagination import paginate
from patients import services as patient_services
from rules import Cap
from staff.decorators import capability_required
from staff.permissions import has_capability
from triage.models import Encounter

from . import services as s
from .models import SurgicalConsent, TheatreStockBatch, TheatreStockItem, TheatreStockMovement
from .models import CANCEL_REASONS, COMPLICATION_KINDS, SurgicalCase, SurgicalProcedure, SurgicalSignOff, SurgicalTeamMember, Theatre, TheatreRecord

LIST_CAPS = (Cap.SURGERY_RECORD, Cap.SURGERY_BOOK)


def _vacant_beds():
    from wards.models import Bed
    return Bed.objects.filter(status="VACANT", ward__active=True).select_related("ward")


def _name(patient):
    profile = patient_services.current_profile(patient)
    return f"{profile.first_name} {profile.last_name}" if profile else ""


def _show(request, exc):
    for message in exc.messages:
        messages.error(request, message)


def theatre_list(request):
    if not request.user.is_authenticated or not any(has_capability(request.user, c) for c in LIST_CAPS):
        raise PermissionDenied
    status = request.GET.get("status", "open")
    qs = SurgicalCase.objects.select_related("encounter__patient", "procedure", "theatre")
    if status == "open":
        qs = qs.filter(status__in=SurgicalCase.OPEN_STATES)
    elif status in dict(SurgicalCase.STATUS):
        qs = qs.filter(status=status)
    else:
        status = "open"
        qs = qs.filter(status__in=SurgicalCase.OPEN_STATES)
    surgeon = request.GET.get("surgeon", "")
    if surgeon:
        qs = qs.filter(surgeon_id=surgeon)
    page = paginate(request, qs.order_by("scheduled_start"), "page")
    rows = [{"case": c, "name": _name(c.encounter.patient)} for c in page]
    caps = {n: has_capability(request.user, getattr(Cap, n)) for n in ("SURGERY_RECORD", "SURGERY_BOOK")}
    return render(request, "surgery/list.html", {
        "page_obj": page, "rows": rows, "status": status, "statuses": SurgicalCase.STATUS,
        "caps": caps, "checklist": SurgicalCase.CHECKLIST, "recovery": TheatreRecord.RECOVERY,
        "cancel_reasons": CANCEL_REASONS, "surgeon": surgeon})


PRE_OP_FIELDS = [("temperature_c", "Temperature (°C)"), ("pulse_bpm", "Pulse (bpm)"),
                 ("systolic_mmhg", "Systolic BP (mmHg)"), ("diastolic_mmhg", "Diastolic BP (mmHg)"),
                 ("respiratory_rate", "Respiratory rate (per min)"), ("spo2_percent", "SpO2 (%)"),
                 ("weight_kg", "Weight (kg)")]


def _readiness(case, consent, team):
    """What is still outstanding before the case can start. Presentation only: the gates are in services.py."""
    checklist = [{"label": label, "done": bool(getattr(case, field))} for field, label in SurgicalCase.CHECKLIST]
    outstanding = [item["label"] for item in checklist if not item["done"]]
    if consent is None:
        outstanding.append("Signed consent form on file")
    if case.pre_op_recorded_at is None:
        outstanding.append("Pre-operative vitals recorded")
    if not any(m.role == "ANAESTHETIST" for m in team):
        outstanding.append("Anaesthetist named on the team")
    return {"checklist": checklist, "outstanding": outstanding, "consent_on_file": consent is not None,
            "team_count": len(team), "pre_op_recorded": case.pre_op_recorded_at is not None,
            "anaesthetist_named": any(m.role == "ANAESTHETIST" for m in team)}


def case_detail(request, pk):
    if not (has_capability(request.user, Cap.SURGERY_RECORD) or has_capability(request.user, Cap.SURGERY_BOOK)):
        raise PermissionDenied
    case = get_object_or_404(SurgicalCase.objects.select_related("encounter__patient", "procedure", "theatre"), pk=pk)
    caps = {n: has_capability(request.user, getattr(Cap, n)) for n in ("SURGERY_RECORD", "SURGERY_BOOK")}
    rows = [{"case": case, "name": _name(case.encounter.patient)}]
    consent = getattr(case, "consent", None)
    team = list(case.team.all())
    signoffs = list(case.sign_offs.select_related("signed_by"))
    signed = {g.role: g for g in signoffs}
    return render(request, "surgery/case.html", {
        "rows": rows, "caps": caps, "checklist": SurgicalCase.CHECKLIST, "recovery": TheatreRecord.RECOVERY,
        "cancel_reasons": CANCEL_REASONS, "complication_kinds": COMPLICATION_KINDS,
        "team_roles": SurgicalTeamMember.ROLES, "signoff_roles": SurgicalSignOff.ROLES,
        "team": team, "team_users": _team_users(), "events": case.anaesthetic_events.all(),
        "observations": case.recovery_observations.all(), "complications": case.complication_entries.all(),
        "signoffs": signoffs,
        "signoff_rows": [{"role": v, "label": l, "signoff": signed.get(v)} for v, l in SurgicalSignOff.ROLES],
        "readiness": _readiness(case, consent, team),
        "stock_used": TheatreStockMovement.objects.filter(case=case, kind="USE")
                                                  .select_related("batch__item").order_by("created_at"),
        "consent": consent,
        "facts": s.case_facts(case),
        "is_surgeon": request.user.pk == case.surgeon_id,
        "record": getattr(case, "record", None),
        "pre_op_fields": PRE_OP_FIELDS,
        "pre_op_rows": [(label, getattr(case, f"pre_op_{key}")) for key, label in PRE_OP_FIELDS],
        "relationship_choices": SurgicalConsent.RELATIONSHIP_CHOICES,
        "stock_batches": [b for b in TheatreStockBatch.objects.select_related("item").order_by("expiry_date")
                          if b.expiry_date >= timezone.localdate() and s.on_hand(b) > 0],
        "vacant_beds": _vacant_beds(),
    })


_RECORDERS = {
    "consent": lambda u, c, d, f: s.record_consent(u, c, d, f.get("form")),
    "team": lambda u, c, d, f: s.add_team_member(u, c, d),
    "anaesthetic": lambda u, c, d, f: s.add_anaesthetic_event(u, c, d),
    "recovery": lambda u, c, d, f: s.add_recovery_observation(u, c, d),
    "complication": lambda u, c, d, f: s.add_complication(u, c, d),
    "signoff": lambda u, c, d, f: s.sign_off(u, c, d.get("role", "")),
    "pre_op": lambda u, c, d, f: s.record_pre_op_vitals(u, c, d),
    "time_out": lambda u, c, d, f: s.time_out(u, c, d),
    "incision": lambda u, c, d, f: s.incision(u, c, d),
    "closure": lambda u, c, d, f: s.closure(u, c, d),
    "sign_out": lambda u, c, d, f: s.sign_out(u, c, d),
}


@require_POST
def record(request, pk, what):
    if not has_capability(request.user, Cap.SURGERY_RECORD):
        raise PermissionDenied
    if what not in _RECORDERS:
        raise PermissionDenied
    case = get_object_or_404(SurgicalCase, pk=pk)
    try:
        _RECORDERS[what](request.user, case, request.POST, request.FILES)
        messages.success(request, "Saved.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("surgery:case", args=[case.pk]))


@require_POST
def checklist(request, pk):
    if not has_capability(request.user, Cap.SURGERY_RECORD):
        raise PermissionDenied
    case = get_object_or_404(SurgicalCase, pk=pk)
    try:
        s.update_checklist(request.user, case, request.POST)
        messages.success(request, "Checklist saved.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("surgery:case", args=[case.pk]))


@require_POST
def start(request, pk):
    if not has_capability(request.user, Cap.SURGERY_RECORD):
        raise PermissionDenied
    case = get_object_or_404(SurgicalCase, pk=pk)
    try:
        s.start(request.user, case, reason=request.POST.get("reason", ""))
        messages.success(request, "Case started in theatre.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("surgery:case", args=[case.pk]))


@require_POST
def complete(request, pk):
    if not has_capability(request.user, Cap.SURGERY_RECORD):
        raise PermissionDenied
    case = get_object_or_404(SurgicalCase, pk=pk)
    try:
        s.complete(request.user, case, request.POST)
        messages.success(request, "Theatre record saved and case completed.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("surgery:case", args=[case.pk]))


@require_POST
def stop(request, pk):
    if not has_capability(request.user, Cap.SURGERY_BOOK):
        raise PermissionDenied
    case = get_object_or_404(SurgicalCase, pk=pk)
    try:
        s.stop(request.user, case, request.POST.get("kind", ""), request.POST.get("reason", ""),
               request.POST.get("reason_code", ""))
        messages.success(request, "Case updated.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("surgery:case", args=[case.pk]))


@require_POST
def book(request, encounter_pk):
    encounter = get_object_or_404(Encounter, pk=encounter_pk)
    try:
        s.book(request.user, encounter, request.POST)
        messages.success(request, "Surgery booked. It is added to the bill as provisional.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect("doctors_portal:consultation", pk=encounter.pk)


@capability_required(Cap.SURGERY_CATALOGUE)
def catalogue(request):
    return render(request, "surgery/catalogue.html", {
        "procedures": SurgicalProcedure.objects.order_by("name"),
        "theatres": Theatre.objects.all()})


@require_POST
@capability_required(Cap.SURGERY_CATALOGUE)
def save_procedure(request, pk=None):
    procedure = get_object_or_404(SurgicalProcedure, pk=pk) if pk else None
    data = {**request.POST.dict(), "active": request.POST.get("active") == "on"}
    try:
        s.save_procedure(request.user, data, procedure=procedure)
        messages.success(request, "Procedure saved.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("surgery:catalogue"))


@require_POST
@capability_required(Cap.SURGERY_CATALOGUE)
def save_theatre(request):
    try:
        s.save_theatre(request.user, {**request.POST.dict(), "active": request.POST.get("active") == "on"})
        messages.success(request, "Theatre saved.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("surgery:catalogue"))


@capability_required(Cap.SURGERY_RECORD)
def stock(request):
    items = TheatreStockItem.objects.order_by("name")
    batches = TheatreStockBatch.objects.select_related("item").order_by("expiry_date")
    rows = []
    for b in batches:
        on_hand = s.on_hand(b)
        rows.append({"b": b, "on_hand": on_hand, "expired": b.expiry_date < timezone.localdate()})
    return render(request, "surgery/stock.html", {
        "items": items, "rows": rows,
        "can_catalogue": has_capability(request.user, Cap.SURGERY_CATALOGUE)})


@require_POST
@capability_required(Cap.SURGERY_CATALOGUE)
def save_stock_item(request):
    try:
        s.save_stock_item(request.user, request.POST)
        messages.success(request, "Item saved.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("surgery:stock"))


@require_POST
@capability_required(Cap.SURGERY_RECORD)
def receive_stock(request, pk):
    item = get_object_or_404(TheatreStockItem, pk=pk)
    try:
        s.receive_stock(request.user, item, request.POST)
        messages.success(request, "Stock received.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("surgery:stock"))


@require_POST
@capability_required(Cap.SURGERY_CATALOGUE)
def adjust_stock(request, pk):
    batch = get_object_or_404(TheatreStockBatch, pk=pk)
    try:
        s.adjust_stock(request.user, batch, request.POST.get("change"), request.POST.get("reason", ""))
        messages.success(request, "Adjustment recorded.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("surgery:stock"))


@require_POST
@capability_required(Cap.SURGERY_RECORD)
def use_stock(request, pk):
    case = get_object_or_404(SurgicalCase, pk=pk)
    batch = get_object_or_404(TheatreStockBatch, pk=request.POST.get("batch"))
    try:
        s.use_stock(request.user, case, batch, request.POST.get("quantity"))
        messages.success(request, "Stock recorded against the case.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("surgery:case", args=[case.pk]))


def _team_users():
    """Active staff accounts that may record surgery, for the team picker."""
    from django.contrib.auth import get_user_model
    from staff.permissions import has_capability
    users = get_user_model().objects.filter(is_active=True).order_by("first_name", "email")
    return [u for u in users if has_capability(u, Cap.SURGERY_RECORD)]
