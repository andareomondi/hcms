"""Radiology screens. Each action calls a service; capabilities are checked there and here."""
import os

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from core.pagination import keep_query, paginate
from patients import services as patient_services
from rules import Cap
from staff.decorators import capability_required
from staff.permissions import has_capability

from . import services as rd
from .models import ImagingOrder, ImagingProcedure, ImagingStudy

WORK_CAPS = (Cap.RADIOLOGY_PERFORM, Cap.RADIOLOGY_REPORT, Cap.RADIOLOGY_VERIFY)


def _show(request, exc):
    for message in exc.messages:
        messages.error(request, message)


def _name(patient):
    profile = patient_services.current_profile(patient)
    return f"{profile.first_name} {profile.last_name}" if profile else ""


def _apply_scope(qs, modality, query):
    """The modality and patient-number filters shared by the state tabs and the table."""
    if modality == "ULTRASOUND":
        qs = qs.filter(procedure__modality="US")
    elif modality == "XRAY":
        qs = qs.filter(procedure__modality="XR")
    if query:
        qs = qs.filter(encounter__patient__hospital_number__icontains=query)
    return qs


def worklist(request):
    user = request.user
    if not user.is_authenticated or not any(has_capability(user, c) for c in WORK_CAPS):
        raise PermissionDenied
    status = request.GET.get("status", "open")
    modality = request.GET.get("modality", "")
    query = (request.GET.get("q") or "").strip()
    # Tab counts follow the modality and search filters, but not the state tab.
    scoped = _apply_scope(ImagingOrder.objects.all(), modality, query)
    counts = dict(scoped.order_by().values_list("status").annotate(n=Count("pk")))
    qs = scoped.select_related("encounter__patient", "procedure").prefetch_related("studies__recorded_by")
    if status == "open":
        qs = qs.filter(status__in=ImagingOrder.OPEN_STATES)
    elif status in dict(ImagingOrder.STATUS):
        qs = qs.filter(status=status)
    else:
        status = "open"
        qs = qs.filter(status__in=ImagingOrder.OPEN_STATES)
    tabs = [{"code": "open", "label": "Open",
             "count": sum(counts.get(code, 0) for code in ImagingOrder.OPEN_STATES)}]
    tabs += [{"code": code, "label": label, "count": counts.get(code, 0)} for code, label in ImagingOrder.STATUS]
    from django.utils import timezone
    from billing import services as billing
    page = paginate(request, qs.order_by("-priority", "ordered_at"), "page")
    now = timezone.now()
    can_credit = has_capability(user, Cap.BILLING_CREDIT)
    rows = []
    for o in page:
        needs_credit = (o.status == "ORDERED" and o.credit_approved_at is None
                        and billing.balance(o.encounter) > 0)
        rows.append({"order": o, "name": _name(o.encounter.patient), "report": rd.current_report(o),
                     "studies": list(o.studies.all()),
                     "needs_credit": needs_credit, "can_credit": can_credit,
                     "turnaround": int((now - o.ordered_at).total_seconds() // 3600),
                     "contrast": o.procedure.uses_contrast})
    caps = {name: has_capability(user, getattr(Cap, name)) for name in
            ("RADIOLOGY_PERFORM", "RADIOLOGY_REPORT", "RADIOLOGY_VERIFY")}
    from radiology.services import radiologists_on_duty
    return render(request, "radiology/worklist.html", {
        "page_obj": page, "rows": rows, "status": status, "statuses": ImagingOrder.STATUS, "caps": caps,
        "tabs": tabs, "keep": keep_query(request),
        "modality": modality, "query": query, "on_duty": radiologists_on_duty(),
        "can_cancel": has_capability(user, Cap.RADIOLOGY_ORDER)})


@require_POST
def action(request, pk):
    if not any(has_capability(request.user, c) for c in WORK_CAPS):
        raise PermissionDenied
    order = get_object_or_404(ImagingOrder.objects.select_related("encounter__patient", "procedure"), pk=pk)
    p = request.POST
    steps = {
        "arrive": lambda: rd.arrive(request.user, order),
        "perform": lambda: rd.perform(request.user, order),
        "report": lambda: rd.report(request.user, order, p),
        "verify": lambda: rd.verify(request.user, order, p.get("reason", "")),
        "release": lambda: rd.release(request.user, order),
        "amend": lambda: rd.amend(request.user, order, p),
    }
    step = steps.get(p.get("action"))
    if step is None:
        messages.error(request, "That action is not known.")
    else:
        try:
            step()
            messages.success(request, "Saved.")
        except ValidationError as exc:
            _show(request, exc)
    return redirect(reverse("radiology:worklist"))


@login_required
def study_file(request, pk):
    """Shows a scan file (PDF, PNG, JPEG, or a DICOM preview) or downloads the original. Served from private media only."""
    study = get_object_or_404(ImagingStudy.objects.select_related("order__encounter__patient"), pk=pk)
    download = request.GET.get("download") == "1"
    rd.authorise_study_view(request.user, study, download=download)  # capability first, then the audit row
    if not study.file:
        raise Http404("No file attached.")
    if download:
        return FileResponse(study.file.open("rb"), as_attachment=True,
                            filename=study.original_name or os.path.basename(study.file.name))
    try:
        kind = rd.stored_kind(study)
        if kind == "DICOM":
            return HttpResponse(rd.dicom_preview_png(study), content_type="image/png")
    except rd.RadiologyError as exc:
        _show(request, exc)
        return redirect(reverse("radiology:worklist"))
    content_types = {"PDF": "application/pdf", "PNG": "image/png", "JPEG": "image/jpeg"}
    return FileResponse(study.file.open("rb"), content_type=content_types.get(kind, "application/octet-stream"))


@capability_required(Cap.RADIOLOGY_CATALOGUE)
def catalogue(request):
    procedures = paginate(request, ImagingProcedure.objects.order_by("name"), "page")
    editing = ImagingProcedure.objects.filter(pk=request.GET.get("edit")).first() if request.GET.get("edit") else None
    return render(request, "radiology/catalogue.html", {
        "page_obj": procedures, "procedures": procedures, "editing": editing,
        "modalities": ImagingProcedure.MODALITY})


@require_POST
@capability_required(Cap.RADIOLOGY_CATALOGUE)
def save_procedure(request, pk=None):
    procedure = get_object_or_404(ImagingProcedure, pk=pk) if pk else None
    data = {**request.POST.dict(), "active": request.POST.get("active") == "on"}
    try:
        rd.save_procedure(request.user, data, procedure=procedure)
        messages.success(request, "Procedure saved.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("radiology:catalogue"))


@require_POST
@capability_required(Cap.RADIOLOGY_ORDER)
def cancel(request, pk):
    order = get_object_or_404(ImagingOrder, pk=pk)
    try:
        rd.cancel_order(request.user, order, request.POST.get("reason", ""))
        messages.success(request, "Scan cancelled.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect("radiology:worklist")


@require_POST
@capability_required(Cap.BILLING_CREDIT)
def approve_credit(request, pk):
    order = get_object_or_404(ImagingOrder, pk=pk)
    try:
        rd.approve_credit(request.user, order, request.POST.get("reason", ""))
        messages.success(request, "Credit approved. The patient can be scanned.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect("radiology:worklist")


@require_POST
@capability_required(Cap.RADIOLOGY_PERFORM)
def add_study(request, pk):
    order = get_object_or_404(ImagingOrder, pk=pk)
    try:
        rd.add_study(request.user, order, request.POST.get("dicom_reference", ""),
                     upload=request.FILES.get("file"))
        messages.success(request, "Images uploaded.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect("radiology:worklist")

