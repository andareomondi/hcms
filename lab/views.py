"""Laboratory screens. Each action calls a service; capabilities are checked there and here."""
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from billing.models import PriceItem
from core.pagination import paginate
from patients import services as patient_services
from rules import Cap
from staff.decorators import capability_required
from staff.permissions import has_capability

from . import services as lab
from .models import LabOrder, LabPanel, TestCatalogue

WORK_CAPS = (Cap.LAB_COLLECT, Cap.LAB_RECEIVE, Cap.LAB_ENTER_RESULT, Cap.LAB_VERIFY, Cap.LAB_AMEND)


def _name(patient):
    profile = patient_services.current_profile(patient)
    return f"{profile.first_name} {profile.last_name}" if profile else ""


def _show(request, exc):
    for message in exc.messages:
        messages.error(request, message)


def worklist(request):
    user = request.user
    if not user.is_authenticated or not any(has_capability(user, c) for c in WORK_CAPS):
        raise PermissionDenied
    status = request.GET.get("status", "open")
    qs = LabOrder.objects.select_related("encounter__patient", "test")
    if status == "open":
        qs = qs.filter(status__in=LabOrder.OPEN_STATES)
    elif status in dict(LabOrder.STATUS):
        qs = qs.filter(status=status)
    else:
        status = "open"
        qs = qs.filter(status__in=LabOrder.OPEN_STATES)
    page = paginate(request, qs.order_by("ordered_at"), "page")
    rows = [{"order": o, "name": _name(o.encounter.patient), "result": lab.current_result(o)} for o in page]
    caps = {c: has_capability(user, getattr(Cap, c)) for c in
            ("LAB_COLLECT", "LAB_RECEIVE", "LAB_ENTER_RESULT", "LAB_VERIFY", "LAB_AMEND")}
    return render(request, "lab/worklist.html", {
        "page_obj": page, "rows": rows, "status": status, "statuses": LabOrder.STATUS, "caps": caps})


@require_POST
def action(request, pk):
    if not any(has_capability(request.user, c) for c in WORK_CAPS):
        raise PermissionDenied
    order = get_object_or_404(LabOrder.objects.select_related("encounter__patient", "test"), pk=pk)
    p = request.POST
    steps = {
        "collect": lambda: lab.collect(request.user, order),
        "receive": lambda: lab.receive(request.user, order),
        "result": lambda: lab.enter_result(request.user, order, p.get("value")),
        "verify": lambda: lab.verify(request.user, order),
        "release": lambda: lab.release(request.user, order),
        "amend": lambda: lab.amend(request.user, order, p.get("value"), p.get("reason")),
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
    return redirect(reverse("lab:worklist"))


@capability_required(Cap.LAB_CATALOGUE)
def catalogue(request):
    tests = paginate(request, TestCatalogue.objects.select_related("price_item").order_by("name"), "page")
    editing = None
    if request.GET.get("edit"):
        editing = TestCatalogue.objects.filter(pk=request.GET["edit"]).first()
    return render(request, "lab/catalogue.html", {
        "page_obj": tests, "tests": tests, "editing": editing,
        "prices": PriceItem.objects.filter(active=True).order_by("name")})


@require_POST
@capability_required(Cap.LAB_CATALOGUE)
def save_test(request, pk=None):
    test = get_object_or_404(TestCatalogue, pk=pk) if pk else None
    data = {**request.POST.dict(), "active": request.POST.get("active") == "on"}
    try:
        lab.save_test(request.user, data, test=test)
        messages.success(request, "Test saved.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("lab:catalogue"))


@capability_required(Cap.PATIENT_VIEW)
def order_label(request, pk):
    """A specimen label with a Code 128 barcode for one lab order."""
    import io
    from django.http import HttpResponse
    from reportlab.graphics.barcode import code128
    from reportlab.lib.pagesizes import A7
    from reportlab.pdfgen import canvas
    from core.audit import log_action
    order = get_object_or_404(LabOrder.objects.select_related("encounter__patient", "test"), pk=pk)
    patient = order.encounter.patient
    code = str(order.pk).replace("-", "")[:12].upper()
    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, pagesize=A7)
    width, height = A7
    pdf.setFont("Helvetica-Bold", 10)
    pdf.drawString(10, height - 22, patient.hospital_number)
    pdf.setFont("Helvetica", 8)
    pdf.drawString(10, height - 36, f"{order.test.name} · {order.test.specimen or 'specimen'}")
    pdf.drawString(10, height - 48, f"Ordered {order.ordered_at:%d %b %Y %H:%M}")
    bar = code128.Code128(code, barHeight=36, barWidth=1.1)
    bar.drawOn(pdf, 10, height - 100)
    pdf.setFont("Helvetica", 7)
    pdf.drawString(10, 12, code)
    pdf.showPage()
    pdf.save()
    log_action(request.user, "lab.label_printed", patient,
               {"description": f"Specimen label printed for {order.test.name}, {patient.hospital_number}."})
    response = HttpResponse(buf.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'inline; filename="label-{code}.pdf"'
    return response


@capability_required(Cap.PATIENT_VIEW)
def encounter_print(request, pk):
    """Printable results for one visit. Only released results print. Results are not sent to the patient electronically."""
    from django.shortcuts import render as _render
    from triage.models import Encounter
    from core.audit import log_action
    encounter = get_object_or_404(Encounter.objects.select_related("patient"), pk=pk)
    rows = []
    for order in encounter.lab_orders.select_related("test").filter(status="RELEASED").order_by("ordered_at"):
        result = lab.current_result(order)
        rows.append({"order": order, "result": result})
    log_action(request.user, "lab.results_printed", encounter.patient,
               {"description": f"Lab results printed for {encounter.patient.hospital_number}."})
    return _render(request, "lab/print.html", {"encounter": encounter, "rows": rows,
                                               "patient": encounter.patient})
