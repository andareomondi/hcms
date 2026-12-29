"""Laboratory screens. Each action calls a service; capabilities are checked there and here."""
import io

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from access.audit_actions import AuditAction
from billing import services as billing
from core.audit import log_action
from core.pagination import paginate
from patients import services as patient_services
from rules import Cap
from staff.decorators import capability_required
from staff.permissions import has_capability

from . import services as lab
from .models import LabOrder, TestCatalogue

WORK_CAPS = (Cap.LAB_COLLECT, Cap.LAB_RECEIVE, Cap.LAB_ENTER_RESULT, Cap.LAB_VERIFY, Cap.LAB_AMEND)
CAP_NAMES = ("LAB_COLLECT", "LAB_RECEIVE", "LAB_ENTER_RESULT", "LAB_VERIFY", "LAB_AMEND", "LAB_ORDER")
# Tab key, label. The order is the order of the tabs on screen.
TABS = [
    ("awaiting_payment", "Awaiting payment"),
    ("to_collect", "To collect"),
    ("to_receive", "To receive at lab"),
    ("to_enter", "To enter results"),
    ("to_verify", "Awaiting verification"),
    ("to_release", "Verified, to release"),
    ("released", "Released"),
    ("cancelled", "Cancelled"),
]
TAB_KEYS = [key for key, _ in TABS]
CLOSED_LIST_LIMIT = 200  # released and cancelled lists show the latest 200, as v1 did


def _name(patient):
    profile = patient_services.current_profile(patient)
    return f"{profile.first_name} {profile.last_name}" if profile else ""


def _person(user):
    return user.get_full_name() or user.get_username()


def _show(request, exc):
    for message in exc.messages:
        messages.error(request, message)


def _caps(user):
    return {name: has_capability(user, getattr(Cap, name)) for name in CAP_NAMES}


def _require_work(user):
    """Lab staff screens: any laboratory work capability. Doctors reach results through the consultation."""
    if not user.is_authenticated or not any(has_capability(user, c) for c in WORK_CAPS):
        raise PermissionDenied


def _plain(number):
    """A limit without trailing zeros: 12.000 shows as 12."""
    return "" if number is None else format(number.normalize(), "f")


def _reference(test):
    if test.result_type != "NUMERIC":
        return test.reference_text or "—"
    if test.ref_low is None and test.ref_high is None:
        return "Not set"
    return f"{_plain(test.ref_low)} – {_plain(test.ref_high)} {test.unit}".strip()


def _latest(order):
    """Current result version, from the prefetched results (no query per row)."""
    versions = list(order.results.all())
    return max(versions, key=lambda r: r.version) if versions else None


def _bucket(order, payable):
    status = order.status
    if status == "ORDERED":
        return "to_collect" if payable else "awaiting_payment"
    if status == "COLLECTED":
        return "to_receive"
    if status == "RECEIVED":
        return "to_enter"
    if status == "RESULTED":
        return "to_verify" if order.report.strip() else "to_enter"
    if status == "VERIFIED":
        return "to_release"
    if status == "RELEASED":
        return "released"
    return "cancelled"


def _row(order, user, payable):
    patient = order.encounter.patient
    result = _latest(order)
    entrant = lab.second_verifier_required() and result is not None and user.pk in {result.entered_by_id, order.report_by_id}
    return {
        "order": order,
        "name": _name(patient),
        "hospital_number": patient.hospital_number,
        "test": order.test,
        "panel": order.panel,
        "indication": order.indication,
        "ordered_by": _person(order.ordered_by),
        "is_orderer": order.ordered_by_id == user.pk,
        "price": order.charge.amount if order.charge_id else order.test.price,
        "charge_status": order.charge.status if order.charge_id else "",
        "payable": payable,
        "reference": _reference(order.test),
        "result": result,
        "entrant": entrant,
        "sample_barcode": order.sample_barcode,
    }


# ---------- ordering (doctor) ----------

# ---------- worklist ----------

@login_required(login_url="staff:login")
def worklist(request):
    user = request.user
    _require_work(user)
    caps = _caps(user)
    tab = request.GET.get("tab", "to_collect")
    if tab not in TAB_KEYS:
        tab = "to_collect"

    open_orders = list(LabOrder.objects.filter(status__in=LabOrder.OPEN_STATES)
                       .select_related("encounter__patient", "test", "panel", "charge", "ordered_by")
                       .prefetch_related("results")
                       .order_by("ordered_at"))
    payable_cache = {}
    buckets = {key: [] for key in TAB_KEYS}
    for order in open_orders:
        payable = False
        if order.status == "ORDERED":
            enc_id = order.encounter_id
            if enc_id not in payable_cache:
                payable_cache[enc_id] = billing.may_release_care(order.encounter)
            payable = payable_cache[enc_id]
        buckets[_bucket(order, payable)].append(order)
    closed = LabOrder.objects.select_related("encounter__patient", "test", "panel", "charge", "ordered_by") \
        .prefetch_related("results")
    buckets["released"] = list(closed.filter(status="RELEASED").order_by("-released_at")[:CLOSED_LIST_LIMIT])
    buckets["cancelled"] = list(closed.filter(status="CANCELLED").order_by("-cancelled_at")[:CLOSED_LIST_LIMIT])

    tabs = [{"key": key, "label": label, "count": len(buckets[key]), "active": key == tab}
            for key, label in TABS]
    page = paginate(request, buckets[tab], "page")
    rows = []
    for order in page:
        rows.append(_row(order, user, payable=tab == "to_collect"))
    return render(request, "lab/worklist.html", {
        "tab": tab, "tabs": tabs, "page_obj": page, "rows": rows, "caps": caps,
    })


# ---------- one order: result entry, report, verification, amendment ----------

@login_required(login_url="staff:login")
def order_detail(request, pk):
    user = request.user
    _require_work(user)
    order = get_object_or_404(LabOrder.objects.select_related(
        "encounter__patient", "test", "panel", "charge", "ordered_by", "received_by", "collected_by",
        "released_by", "cancelled_by", "report_by").prefetch_related("results__entered_by",
                                                                        "results__verified_by"), pk=pk)
    caps = _caps(user)
    versions = sorted(order.results.all(), key=lambda r: r.version)
    latest = versions[-1] if versions else None
    entrant = lab.second_verifier_required() and latest is not None and user.pk in {latest.entered_by_id, order.report_by_id}
    return render(request, "lab/order_detail.html", {
        "order": order,
        "test": order.test,
        "versions": versions,
        "latest": latest,
        "is_entrant": entrant,
        "is_orderer": order.ordered_by_id == user.pk,
        "reference": _reference(order.test),
        "patient_name": _name(order.encounter.patient),
        "ordered_by": _person(order.ordered_by),
        "caps": caps,
        "report_min": lab.REPORT_MIN_CHARS,
        "panel_name": order.panel.name if order.panel_id else "",
        "is_latest_entrant": lab.second_verifier_required() and latest is not None and latest.entered_by_id == user.pk,
    })


# ---------- steps and forms (one endpoint, each step checked in services) ----------

@require_POST
def action(request, pk):
    user = request.user
    if not user.is_authenticated or not (any(has_capability(user, c) for c in WORK_CAPS)
                                         or has_capability(user, Cap.LAB_ORDER)):
        raise PermissionDenied
    order = get_object_or_404(LabOrder.objects.select_related("encounter__patient", "test"), pk=pk)
    p = request.POST
    steps = {
        "collect": lambda: lab.collect(user, order),
        "receive": lambda: lab.receive(user, order, barcode=p.get("barcode", "")),
        "result": lambda: lab.enter_result(user, order, p.get("value")),
        "report": lambda: lab.submit_report(user, order, p.get("report")),
        "verify": lambda: lab.verify(user, order),
        "release": lambda: lab.release(user, order),
        "amend": lambda: lab.amend(user, order, p.get("value"), p.get("reason")),
        "cancel": lambda: lab.cancel(user, order, p.get("reason")),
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
    if p.get("from") == "detail":
        return redirect(reverse("lab:order_detail", args=[order.pk]))
    return redirect(reverse("lab:worklist"))


@capability_required(Cap.LAB_CATALOGUE)
def catalogue(request):
    tests = paginate(request, TestCatalogue.objects.order_by("name"), "page")
    editing = None
    if request.GET.get("edit"):
        editing = TestCatalogue.objects.filter(pk=request.GET["edit"]).first()
    return render(request, "lab/catalogue.html", {
        "page_obj": tests, "tests": tests, "editing": editing,
        "result_types": TestCatalogue.RESULT_TYPES})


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
    from reportlab.graphics.barcode import code128
    from reportlab.lib.pagesizes import A7
    from reportlab.pdfgen import canvas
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
    if order.sample_barcode:
        pdf.drawString(10, height - 60, f"Sample {order.sample_barcode}")
    bar = code128.Code128(code, barHeight=36, barWidth=1.1)
    bar.drawOn(pdf, 10, height - 110)
    pdf.setFont("Helvetica", 7)
    pdf.drawString(10, 12, code)
    pdf.showPage()
    pdf.save()
    log_action(request.user, AuditAction.LAB_LABEL_PRINTED, patient,
               {"description": f"Specimen label printed for {order.test.name}, {patient.hospital_number}."})
    response = HttpResponse(buf.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'inline; filename="label-{code}.pdf"'
    return response


@capability_required(Cap.PATIENT_VIEW)
def encounter_print(request, pk):
    """Printable results for one visit. Only released results print. Results are not sent to the patient electronically."""
    from triage.models import Encounter
    encounter = get_object_or_404(Encounter.objects.select_related("patient"), pk=pk)
    rows = []
    released = encounter.lab_orders.select_related("test", "ordered_by", "released_by", "panel") \
        .prefetch_related("results__entered_by", "results__verified_by") \
        .filter(status="RELEASED").order_by("ordered_at")
    for order in released:
        versions = sorted(order.results.all(), key=lambda r: r.version)
        rows.append({"order": order, "versions": versions, "result": versions[-1] if versions else None,
                     "ordered_by": _person(order.ordered_by),
                     "released_by": _person(order.released_by) if order.released_by_id else ""})
    log_action(request.user, AuditAction.LAB_RESULTS_PRINTED, encounter.patient,
               {"description": f"Lab results printed for {encounter.patient.hospital_number}."})
    return render(request, "lab/print.html", {"encounter": encounter, "rows": rows,
                                              "patient": encounter.patient})
