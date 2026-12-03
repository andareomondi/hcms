"""Pharmacy screens. Each action calls a service; capabilities are checked there and here."""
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

from . import services as ph
from .models import Medicine, Prescription, StockBatch

DISPENSE_CAPS = (Cap.PHARMACY_DISPENSE,)


def _name(patient):
    profile = patient_services.current_profile(patient)
    return f"{profile.first_name} {profile.last_name}" if profile else ""


def _show(request, exc):
    for message in exc.messages:
        messages.error(request, message)


@capability_required(Cap.PHARMACY_DISPENSE)
def worklist(request):
    rx = paginate(request, Prescription.objects.filter(status__in=Prescription.OPEN_STATES)
                  .select_related("encounter__patient", "medicine").order_by("prescribed_at"), "page")
    rows = [{"rx": p, "name": _name(p.encounter.patient), "on_hand": ph.total_on_hand(p.medicine),
             "remaining": p.quantity - sum(d.quantity for d in p.dispenses.all())} for p in rx]
    return render(request, "pharmacy/worklist.html", {"page_obj": rx, "rows": rows})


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
    try:
        ph.dispense(request.user, rx, quantity, batch=batch,
                    patient_instructions=request.POST.get("patient_instructions", ""))
        messages.success(request, "Dispensed and added to the bill as provisional.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect("pharmacy:worklist")


def stock(request):
    if not request.user.is_authenticated or not any(
            has_capability(request.user, c) for c in (Cap.PHARMACY_STOCK, Cap.PHARMACY_CATALOGUE)):
        raise PermissionDenied
    medicines = paginate(request, Medicine.objects.all().order_by("generic_name", "strength"), "page")
    editing = Medicine.objects.filter(pk=request.GET.get("edit")).first() if request.GET.get("edit") else None
    batches = StockBatch.objects.select_related("medicine").order_by("expiry_date")
    batch_rows = [{"batch": b, "on_hand": ph.on_hand(b), "state": ph.expiry_state(b)} for b in batches]
    low = [{"medicine": m, "on_hand": ph.total_on_hand(m)} for m in Medicine.objects.filter(active=True)
           if m.reorder_level and ph.total_on_hand(m) <= m.reorder_level]
    can_catalogue = has_capability(request.user, Cap.PHARMACY_CATALOGUE)
    can_stock = has_capability(request.user, Cap.PHARMACY_STOCK)
    return render(request, "pharmacy/stock.html", {
        "page_obj": medicines, "medicines": medicines, "editing": editing, "batch_rows": batch_rows,
        "low": low, "prices": PriceItem.objects.filter(active=True).order_by("name"),
        "can_catalogue": can_catalogue, "can_stock": can_stock})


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
@capability_required(Cap.PHARMACY_STOCK)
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
        ph.adjust_stock(request.user, batch, request.POST.get("quantity", ""), request.POST.get("reason", ""),
                        kind=kind)
        messages.success(request, "Stock changed and recorded.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("pharmacy:stock"))
