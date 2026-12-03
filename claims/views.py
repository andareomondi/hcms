"""SHA claim record screens. Each action calls a service."""
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from core.pagination import paginate
from patients import services as patient_services
from patients.models import Patient
from rules import Cap
from staff.decorators import capability_required
from triage.models import Encounter

from . import services as c
from .models import ClaimRecord


def _name(patient):
    profile = patient_services.current_profile(patient)
    return f"{profile.first_name} {profile.last_name}" if profile else ""


def _show(request, exc):
    for message in exc.messages:
        messages.error(request, message)


@capability_required(Cap.CLAIM_MANAGE)
def claim_list(request):
    page = paginate(request, ClaimRecord.objects.select_related("encounter__patient").order_by("-prepared_at"), "page")
    rows = [{"claim": cl, "name": _name(cl.encounter.patient)} for cl in page]
    return render(request, "claims/list.html", {"page_obj": page, "rows": rows,
                                                "decisions": [("APPROVED", "Approved"), ("PARTLY_APPROVED", "Partly approved"), ("REJECTED", "Rejected")]})


@require_POST
@capability_required(Cap.CLAIM_MANAGE)
def prepare(request):
    patient = Patient.objects.filter(hospital_number=(request.POST.get("hospital_number") or "").strip()).first()
    encounter = Encounter.objects.filter(pk=request.POST.get("encounter") or None, patient=patient).first() \
        if patient and request.POST.get("encounter") else None
    if encounter is None:
        messages.error(request, "Choose a visit for that hospital number.")
        return redirect(reverse("claims:list"))
    try:
        c.prepare(request.user, encounter, request.POST.get("member_number", ""))
        messages.success(request, "Claim record prepared.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("claims:list"))


@require_POST
@capability_required(Cap.CLAIM_MANAGE)
def act(request, pk):
    claim = get_object_or_404(ClaimRecord, pk=pk)
    p = request.POST
    try:
        if p.get("action") == "submit":
            c.submit(request.user, claim)
        elif p.get("action") == "decide":
            c.decide(request.user, claim, p.get("decision", ""), p.get("approved_amount", ""), p.get("reason", ""))
        elif p.get("action") == "correct":
            c.correct(request.user, claim, p.get("member_number", ""), p.get("reason", ""))
        else:
            messages.error(request, "That action is not known.")
            return redirect(reverse("claims:list"))
        messages.success(request, "Saved.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("claims:list"))
