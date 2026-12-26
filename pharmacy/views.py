"""Pharmacy screens. Each action calls a service; capabilities are checked there and here."""
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.pagination import paginate
from nursing.services import prescriptions_waiting_to_give as waiting_to_give
from patients import services as patient_services
from rules import Cap
from staff.decorators import capability_required
from staff.permissions import has_capability

from . import services as ph
from .models import Medicine, Prescription, SerialUnit, StockAdjustment, StockBatch

DISPENSE_CAPS = (Cap.PHARMACY_DISPENSE,)


def _name(patient):
    profile = patient_services.current_profile(patient)
    return f"{profile.first_name} {profile.last_name}" if profile else ""


def _show(request, exc):
    for message in exc.messages:
        messages.error(request, message)


@capability_required(Cap.PHARMACY_DISPENSE)
def worklist(request):
    rx = paginate(request, Prescription.objects.filter(status__in=Prescription.OPEN_STATES, source="FORMULARY")
                  .select_related("encounter__patient", "medicine", "prescribed_by").order_by("prescribed_at"), "page")
    from django.utils import timezone
    from rules import queue_priorities
    from triage.models import QueueEntry
    now = timezone.now()
    rows = []
    for p in rx:
        priority = QueueEntry.objects.filter(encounter=p.encounter).values_list("priority", flat=True).first() or 1
        dispenses = list(p.dispenses.order_by("dispensed_at"))
        last = dispenses[-1] if dispenses else None
        dispensed = sum(d.quantity for d in dispenses)
        packs = list(SerialUnit.objects.filter(medicine=p.medicine, doses_remaining__gt=0,
                                               batch__expiry_date__gte=timezone.localdate(now))
                     .select_related("batch").order_by("batch__expiry_date", "received_at"))
        rows.append({"rx": p, "name": _name(p.encounter.patient), "on_hand": ph.total_on_hand(p.medicine),
                     "packs": packs,
                     "remaining": p.quantity - dispensed, "dispensed": dispensed,
                     "dispense_count": len(dispenses),
                     "allergy_hits": ph.allergy_conflicts(p.encounter.patient, p.medicine),
                     "prescriber": p.prescribed_by.get_full_name() or p.prescribed_by.email,
                     "priority": queue_priorities().get(priority, "Routine"), "priority_level": priority,
                     "age_hours": int((now - p.prescribed_at).total_seconds() // 3600),
                     "checks": p.check_count, "can_dispense": p.check_count >= 2 and p.checked_by_id == request.user.pk,
                     "last_dispense": last})
    rows.sort(key=lambda r: (-r["priority_level"], r["rx"].prescribed_at))
    unpriced = None
    if request.GET.get("unpriced"):
        try:
            unpriced = Medicine.objects.filter(pk=request.GET["unpriced"]).first()
        except ValidationError:
            unpriced = None
    for row in rows:
        row["state"] = ("stock" if row["on_hand"] == 0
                        else "ready" if row["checks"] >= 2 else "check")
    summary = {key: sum(1 for r in rows if r["state"] == key) for key in ("ready", "check", "stock")}
    return render(request, "pharmacy/worklist.html", {
        "page_obj": rx, "rows": rows, "unpriced": unpriced, "summary": summary,
        "tabs": [("ready", "Ready to dispense", summary["ready"]),
                 ("check", "Needs a second check", summary["check"]),
                 ("stock", "Out of stock", summary["stock"])],
        "can_price": has_capability(request.user, Cap.PHARMACY_CATALOGUE)})


@require_POST
@capability_required(Cap.PHARMACY_DISPENSE)
def dispense(request, pk):
    rx = get_object_or_404(Prescription, pk=pk)
    try:
        quantity = int(request.POST.get("quantity", "0"))
    except ValueError:
        messages.error(request, "Enter a whole number.")
        return redirect("pharmacy:worklist")
    batch = None
    if request.POST.get("batch"):
        try:
            batch = StockBatch.objects.filter(pk=request.POST["batch"]).first()
        except (ValueError, ValidationError):
            batch = None
    serial = None
    if request.POST.get("serial"):
        try:
            serial = SerialUnit.objects.filter(pk=request.POST["serial"]).first()
        except (ValueError, ValidationError):
            serial = None
    try:
        ph.dispense(request.user, rx, quantity, batch=batch, serial=serial,
                    patient_instructions=request.POST.get("patient_instructions", ""),
                    emergency_reason=request.POST.get("emergency_reason", ""))
        messages.success(request, "Dispensed. Billed as provisional, or recorded as an emergency with no payment.")
    except ph.UnpricedMedicine as exc:
        messages.error(request, exc.messages[0])
        return redirect(f"{reverse('pharmacy:worklist')}?unpriced={exc.medicine_pk}")
    except ValidationError as exc:
        _show(request, exc)
    return redirect("pharmacy:worklist")


def _expiry_text(days):
    """Days until expiry as plain text. Negative means already expired."""
    if days < 0:
        return f"Expired {-days} day{'s' if days != -1 else ''} ago"
    if days == 0:
        return "Expires today"
    return f"{days} day{'s' if days != 1 else ''} left"


def _serial_rows(today):
    """Every pack, soonest expiry first. Packs are listed, never deleted, so used-up packs stay visible."""
    rows = []
    for pack in SerialUnit.objects.select_related("medicine", "batch").order_by("batch__expiry_date", "received_at"):
        days = (pack.batch.expiry_date - today).days
        rows.append({"pack": pack, "days_text": _expiry_text(days), "expired": days < 0})
    return rows


@capability_required(Cap.PHARMACY_STOCK)
def serials(request):
    """The serial list on its own page. The Serials tab on the stock page shows the same table."""
    today = timezone.localdate()
    return render(request, "pharmacy/serials.html", {
        "serial_rows": _serial_rows(today), "serial_problems": ph.reconcile_serials()})


def stock(request):
    if not request.user.is_authenticated or not any(
            has_capability(request.user, c) for c in (Cap.PHARMACY_STOCK, Cap.PHARMACY_CATALOGUE)):
        raise PermissionDenied
    today = timezone.localdate()
    medicines = paginate(request, Medicine.objects.select_related("allergen_class")
                         .order_by("generic_name", "strength"), "page")
    editing = Medicine.objects.filter(pk=request.GET.get("edit")).first() if request.GET.get("edit") else None
    batches = StockBatch.objects.select_related("medicine").order_by("expiry_date")
    batch_rows = []
    for b in batches:
        days = (b.expiry_date - today).days
        batch_rows.append({"batch": b, "on_hand": ph.on_hand(b), "state": ph.expiry_state(b, today=today),
                           "days": days, "days_text": _expiry_text(days)})
    totals = {m.pk: ph.total_on_hand(m) for m in Medicine.objects.all()}
    active = [m for m in Medicine.objects.filter(active=True)]
    low = [{"medicine": m, "on_hand": totals[m.pk]} for m in active
           if m.reorder_level and totals[m.pk] <= m.reorder_level]
    out = [{"medicine": m, "on_hand": 0} for m in active if totals[m.pk] == 0]
    medicine_rows = []
    for m in medicines:
        total = totals[m.pk]
        state = "OUT" if total == 0 else "LOW" if m.reorder_level and total <= m.reorder_level else "OK"
        medicine_rows.append({"m": m, "on_hand": total, "state": state})
    expiring_rows = [r for r in batch_rows if r["state"] in ("EXPIRING", "EXPIRED")]
    expiring_soon = sum(1 for r in batch_rows if r["state"] == "EXPIRING")
    expired = sum(1 for r in batch_rows if r["state"] == "EXPIRED")
    pending = list(StockAdjustment.objects.filter(status="PENDING").select_related("batch__medicine", "requested_by")[:50])
    can_catalogue = has_capability(request.user, Cap.PHARMACY_CATALOGUE)
    can_stock = has_capability(request.user, Cap.PHARMACY_STOCK)
    can_receive = has_capability(request.user, Cap.PHARMACY_RECEIVE)
    can_approve = has_capability(request.user, Cap.PHARMACY_APPROVE)
    serial_rows = _serial_rows(today) if can_stock else []
    serial_problems = ph.reconcile_serials() if can_stock else []
    waiting_qs = waiting_to_give()
    waiting_count = waiting_qs.count()
    waiting_rows = [{"rx": rx, "dispensed": sum(d.quantity for d in rx.dispenses.all()),
                     "last": rx.dispenses.order_by("-dispensed_at").first()}
                    for rx in waiting_qs[:200]]
    tabs = [("all", "All medicines", medicines.paginator.count),
            ("low", "Low stock", len(low)),
            ("expiring", "Expiring or expired", len(expiring_rows)),
            ("out", "Out of stock", len(out)),
            ("batches", "Batches", len(batch_rows)),
            ("serials", "Serials", len(serial_rows) if can_stock else None),
            ("waiting", "Waiting to give", waiting_count),
            ("approvals", "Awaiting approval", len(pending)),
            ("receive", "Receive stock", None)]
    return render(request, "pharmacy/stock.html", {
        "pending_adjustments": pending, "tabs": tabs, "waiting_count": waiting_count,
        "waiting_rows": waiting_rows,
        "page_obj": medicines, "medicines": medicines, "medicine_rows": medicine_rows,
        "editing": editing, "batch_rows": batch_rows, "expiring_rows": expiring_rows,
        "low": low, "out": out, "expiring_soon": expiring_soon, "expired": expired,
        "serial_rows": serial_rows, "serial_problems": serial_problems,
        "can_catalogue": can_catalogue, "can_stock": can_stock,
        "can_receive": can_receive, "can_approve": can_approve})


@require_POST
@capability_required(Cap.PHARMACY_CATALOGUE)
def save_medicine(request, pk=None):
    medicine = get_object_or_404(Medicine, pk=pk) if pk else None
    data = {**request.POST.dict(), "controlled": request.POST.get("controlled") == "on",
            "active": request.POST.get("active") == "on"}
    try:
        ph.save_medicine(request.user, data, medicine=medicine)
        messages.success(request, "Medicine saved.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("pharmacy:stock"))


@require_POST
@capability_required(Cap.PHARMACY_RECEIVE)
def receive(request, pk):
    medicine = get_object_or_404(Medicine, pk=pk)
    try:
        ph.receive_stock(request.user, medicine, request.POST)
        messages.success(request, "Stock received.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("pharmacy:stock"))


@require_POST
@capability_required(Cap.PHARMACY_STOCK)
def change_stock(request, pk):
    batch = get_object_or_404(StockBatch, pk=pk)
    kind = request.POST.get("kind", "ADJUST")
    try:
        ph.request_adjustment(request.user, batch, request.POST.get("quantity", ""), request.POST.get("reason", ""),
                              kind=kind)
        messages.success(request, "Change requested. It applies when a different pharmacy manager approves it.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("pharmacy:stock"))


@require_POST
@capability_required(Cap.PHARMACY_DISPENSE)
def check_dispense(request, pk):
    rx = get_object_or_404(Prescription, pk=pk)
    try:
        ph.confirm_check(request.user, rx)
        messages.success(request, "Check recorded.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect("pharmacy:worklist")


@require_POST
@capability_required(Cap.PHARMACY_APPROVE)
def decide_adjustment(request, pk):
    adj = get_object_or_404(StockAdjustment, pk=pk)
    approve = request.POST.get("decision") == "approve"
    try:
        ph.decide_adjustment(request.user, adj, approve, request.POST.get("note", ""))
        messages.success(request, "Adjustment approved and applied." if approve else "Adjustment rejected.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("pharmacy:stock"))


@capability_required(Cap.PHARMACY_DISPENSE)
def dispense_label(request, pk):
    """A printable label for one dispense: patient, medicine, dose, batch and expiry."""
    import io
    from django.http import HttpResponse
    from reportlab.lib.pagesizes import A6
    from reportlab.pdfgen import canvas
    from core.audit import log_action
    from xml.sax.saxutils import escape as _esc  # noqa: F401  (kept for parity with other PDFs)
    from pharmacy.models import Dispense
    record = get_object_or_404(Dispense.objects.select_related("prescription__medicine",
                                                               "prescription__encounter__patient", "batch"), pk=pk)
    rx = record.prescription
    patient = rx.encounter.patient
    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, pagesize=A6)
    width, height = A6
    y = height - 24
    lines = [
        (f"{_name(patient)}", "Helvetica-Bold", 11),
        (f"Hospital number: {patient.hospital_number}", "Helvetica", 9),
        (f"{rx.medicine}", "Helvetica-Bold", 10),
        (f"Dose: {rx.dose} · {rx.frequency} · {rx.duration_days} day(s)", "Helvetica", 9),
        (f"Quantity dispensed: {record.quantity}", "Helvetica", 9),
        (f"Batch {record.batch.batch_number} · expires {record.batch.expiry_date:%d %b %Y}", "Helvetica", 9),
    ]
    if record.patient_instructions or rx.instructions:
        lines.append((f"Instructions: {record.patient_instructions or rx.instructions}"[:140], "Helvetica", 9))
    lines.append((f"Dispensed {record.dispensed_at:%d %b %Y %H:%M} by {record.dispensed_by.email}", "Helvetica", 7))
    for text, font, size in lines:
        pdf.setFont(font, size)
        pdf.drawString(16, y, text[:90])
        y -= size + 8
    pdf.showPage()
    pdf.save()
    log_action(request.user, "pharmacy.label_printed", patient,
               {"description": f"Dispense label printed for {patient.hospital_number}."})
    response = HttpResponse(buf.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'inline; filename="label-{patient.hospital_number}.pdf"'
    return response
