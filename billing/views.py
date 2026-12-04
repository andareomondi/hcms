from django.contrib import messages
from django.db.models import Sum
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from core.pagination import keep_query, paginate
from patients import services as patient_services
from rules import Cap
from staff.decorators import capability_required
from staff.permissions import has_capability
from triage.models import Encounter

from . import services as b
from .models import Charge, Discount, PriceItem, PriceRevision, Payment, Refund, RefundRequest  # noqa: F401
from .pdf import bill_pdf
from .unpriced import unpriced_items

BILLING_CAPS = (Cap.BILLING_POST, Cap.BILLING_PAY, Cap.BILLING_REFUND)


def _name(patient):
    profile = patient_services.current_profile(patient)
    return f"{profile.first_name} {profile.last_name}" if profile else ""


@login_required
def receipt(request, pk):
    if not _any_billing(request.user):
        raise PermissionDenied
    payment = get_object_or_404(Payment.objects.select_related("encounter__patient", "recorded_by"), pk=pk)
    encounter = payment.encounter
    return render(request, "billing/receipt.html", {
        "payment": payment, "name": _name(encounter.patient), "balance": b.balance(encounter)})


def _any_billing(user):
    return any(has_capability(user, cap) for cap in BILLING_CAPS)


def _fail(request, exc):
    for message in getattr(exc, "messages", [str(exc)]):
        messages.error(request, message)


@login_required
def desk(request):
    """Visits with charges, newest first. Shows what is waiting for approval and what is owing."""
    if not _any_billing(request.user):
        raise PermissionDenied
    encounters = paginate(request, Encounter.objects.filter(charges__isnull=False).distinct()
                          .select_related("patient").order_by("-opened_at"))
    rows = []
    for enc in encounters.object_list:
        provisional = enc.charges.filter(status="PROVISIONAL").aggregate(total=Sum("amount"))["total"] or 0
        rows.append({"encounter": enc, "name": _name(enc.patient), "balance": b.balance(enc),
                     "provisional": provisional, "waiting": enc.charges.filter(status="PROVISIONAL").count(),
                     "cleared": b.prepay_cleared(enc)})
    encounters.object_list = rows
    return render(request, "billing/desk.html", {"rows": encounters, "keep": keep_query(request)})


@login_required
def encounter_billing(request, pk):
    if not _any_billing(request.user):
        raise PermissionDenied
    encounter = get_object_or_404(Encounter.objects.select_related("patient"), pk=pk)
    charges = paginate(request, encounter.charges.select_related("price_item").order_by("created_at"),
                       "charges_page")
    payments = paginate(request, encounter.payments.order_by("-recorded_at"), "payments_page")
    refunds = paginate(request, encounter.refunds.order_by("-paid_at"), "refunds_page")
    for charge in charges.object_list:
        charge.reversible = charge.status == "APPROVED" and charge.kind != "REVERSAL"
    return render(request, "billing/encounter.html", {
        "encounter": encounter, "name": _name(encounter.patient),
        "provisional": encounter.charges.filter(status="PROVISIONAL").aggregate(total=Sum("amount"))["total"] or 0,
        "provisional_count": encounter.charges.filter(status="PROVISIONAL").count(), "charges": charges, "payments": payments, "refunds": refunds,
        "keep": keep_query(request), "balance": b.balance(encounter), "billed": b.billed(encounter),
        "paid": b.paid(encounter), "refunded": b.refunded(encounter), "owed_back": b.owed_back(encounter),
        "cleared": b.prepay_cleared(encounter),
        "can_post": has_capability(request.user, Cap.BILLING_POST),
        "can_pay": has_capability(request.user, Cap.BILLING_PAY),
        "can_refund": has_capability(request.user, Cap.BILLING_REFUND),
        "methods": Payment.METHOD, "refund_methods": Refund.METHOD,
        "refund_requests": encounter.refund_requests.order_by("-requested_at")[:10],
        "can_lead": has_capability(request.user, Cap.BILLING_LEAD),
        "discountable": [c for c in encounter.charges.filter(status="APPROVED", amount__gt=0).order_by("created_at")
                         if c.amount - b.discounts_on(c) > 0]})


@require_POST
@login_required
def encounter_action(request, pk):
    encounter = get_object_or_404(Encounter, pk=pk)
    p, user = request.POST, request.user
    try:
        action = p.get("action")
        if action == "approve":
            count = b.approve_charges(user, encounter)
            messages.success(request, f"Approved {count} charge(s).")
        elif action == "void":
            charge = get_object_or_404(Charge, pk=p.get("charge_id"), encounter=encounter)
            b.void_charge(user, charge, p.get("reason", ""))
            messages.success(request, "Charge voided.")
        elif action == "approve_one":
            charge = get_object_or_404(Charge, pk=p.get("charge_id"), encounter=encounter)
            b.approve_charge(user, charge)
            messages.success(request, f"Approved {charge.description}.")
        elif action == "payment":
            if p.get("confirm") != "on":
                raise ValidationError("Tick the confirmation before recording the payment.")
            payment = b.record_payment(
                user, encounter, amount=p.get("amount", ""), method=p.get("method", ""),
                reference=p.get("reference", ""), payer_type=p.get("payer_type", "SELF"),
                payer_name=p.get("payer_name", ""), payer_relationship=p.get("payer_relationship", ""),
                payer_id_number=p.get("payer_id_number", ""), payer_phone=p.get("payer_phone", ""))
            messages.success(request, f"Recorded {payment.receipt_number}.")
        elif action == "reverse":
            charge = get_object_or_404(Charge, pk=p.get("charge_id"), encounter=encounter)
            b.reverse_charge(user, charge, amount=p.get("amount", ""), reason=p.get("reason", ""))
            messages.success(request, "Charge reversed. The original stays on the record.")
        elif action == "refund_request":
            b.request_refund(user, encounter, amount=p.get("amount", ""), method=p.get("method", ""),
                             reason=p.get("reason", ""), reference=p.get("reference", ""))
            messages.success(request, "Refund requested. The billing lead must approve it.")
        elif action in ("refund_approve", "refund_reject"):
            req = get_object_or_404(RefundRequest, pk=p.get("refund_id"), encounter=encounter)
            b.decide_refund(user, req, action == "refund_approve", p.get("note", ""))
            messages.success(request, "Refund approved. A third person now confirms the payout."
                             if action == "refund_approve" else "Refund rejected.")
        elif action == "refund_confirm":
            req = get_object_or_404(RefundRequest, pk=p.get("refund_id"), encounter=encounter)
            b.confirm_refund(user, req)
            messages.success(request, "Refund paid and recorded.")
        elif action == "discount":
            charge = get_object_or_404(Charge, pk=p.get("charge_id"), encounter=encounter)
            b.grant_discount(user, charge, amount=p.get("amount", ""), reason=p.get("reason", ""))
            messages.success(request, "Discount recorded.")
        else:
            raise Http404
    except ValidationError as exc:
        _fail(request, exc)
    return redirect("billing:encounter", pk=encounter.pk)


@login_required
def prices(request):
    if not has_capability(request.user, Cap.BILLING_PRICES):
        raise PermissionDenied
    items = paginate(request, PriceItem.objects.order_by("name"))
    items.object_list = list(items.object_list)
    history = paginate(request, PriceRevision.objects.select_related("item", "changed_by")
                       .order_by("-changed_at"), "history_page")
    return render(request, "billing/prices.html", {"rows": items, "history": history, "keep": keep_query(request)})


@require_POST
@login_required
def create_price(request):
    p = request.POST
    try:
        item = b.create_price_item(request.user, p.get("code", ""), p.get("name", ""), p.get("amount", ""),
                                   p.get("reason", ""))
        messages.success(request, f"{item.name} added at KES {item.amount}. Link it in the catalogue that uses it.")
    except (ValidationError, b.BillingError) as exc:
        _fail(request, exc)
    return redirect("billing:prices")


@require_POST
@login_required
def set_price(request, pk):
    item = get_object_or_404(PriceItem, pk=pk)
    try:
        b.set_price(request.user, item, request.POST.get("amount", ""), request.POST.get("reason", ""))
        messages.success(request, f"{item.name} now costs KES {item.amount}.")
    except ValidationError as exc:
        _fail(request, exc)
    return redirect("billing:prices")


@login_required
def bill_pdf_view(request, pk):
    if not _any_billing(request.user):
        raise PermissionDenied
    encounter = get_object_or_404(Encounter.objects.select_related("patient"), pk=pk)
    from django.http import HttpResponse
    response = HttpResponse(bill_pdf(encounter, _name(encounter.patient)), content_type="application/pdf")
    response["Content-Disposition"] = f'inline; filename="bill-{encounter.patient.hospital_number}.pdf"'
    return response


@login_required
def unpriced(request):
    """Catalogue items without a price. Only people who can set prices see this page."""
    if not has_capability(request.user, Cap.BILLING_PRICES):
        raise PermissionDenied
    rows = unpriced_items()
    for row in rows:
        row["can_edit"] = has_capability(request.user, row["cap"])
    return render(request, "billing/unpriced.html", {"rows": rows})
