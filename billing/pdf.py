"""Printable bill (PDF) for one visit. Amounts in KES, no VAT. Built from the ledger; nothing is stored."""
from io import BytesIO

from django.conf import settings
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from . import services as b
from .models import Charge, Discount, Payment, Refund


def _money(value):
    return f"{value:,.2f}"


def bill_pdf(encounter, patient_name):
    styles = getSampleStyleSheet()
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=36, rightMargin=36, topMargin=36, bottomMargin=36)
    story = [
        Paragraph(f"<b>{getattr(settings, 'HOSPITAL_NAME', 'Hospital')}</b> · Bill", styles["Title"]),
        Paragraph(f"Patient: {patient_name} · Hospital number: {encounter.patient.hospital_number}", styles["Normal"]),
        Paragraph(f"Visit opened {timezone.localtime(encounter.opened_at):%d %b %Y %H:%M} · "
                  f"Printed {timezone.localtime():%d %b %Y %H:%M}", styles["Normal"]),
        Spacer(1, 12),
    ]
    rows = [["Date", "Item", "Status", "Amount (KES)"]]
    for charge in Charge.objects.filter(encounter=encounter).exclude(status="VOIDED").order_by("created_at"):
        rows.append([timezone.localtime(charge.created_at).strftime("%d %b %H:%M"), charge.description,
                     charge.get_status_display(), _money(charge.amount)])
    for d in Discount.objects.filter(charge__encounter=encounter).select_related("charge").order_by("granted_at"):
        rows.append([timezone.localtime(d.granted_at).strftime("%d %b %H:%M"),
                     f"Discount on {d.charge.description}: {d.reason}", "Discount", _money(-d.amount)])
    table = Table(rows, colWidths=[90, 250, 90, 90], repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("ALIGN", (3, 0), (3, -1), "RIGHT"),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#94a3b8")),
    ]))
    story += [table, Spacer(1, 12)]
    summary = [
        ["Billed (approved, after discounts)", _money(b.billed(encounter))],
        ["Paid", _money(b.paid(encounter))],
        ["Refunded", _money(b.refunded(encounter))],
        ["Balance owed by patient", _money(max(b.balance(encounter), 0))],
    ]
    if b.owed_back(encounter) > 0:
        summary.append(["Owed back to patient", _money(b.owed_back(encounter))])
    totals = Table(summary, colWidths=[330, 150])
    totals.setStyle(TableStyle([("ALIGN", (1, 0), (1, -1), "RIGHT"), ("FONTSIZE", (0, 0), (-1, -1), 10)]))
    story += [totals, Spacer(1, 12)]
    receipts = [f"{p.receipt_number}: KES {_money(p.amount)} by {p.get_method_display()} ({p.payer_display})"
                for p in Payment.objects.filter(encounter=encounter).order_by("recorded_at")]
    if receipts:
        story.append(Paragraph("<b>Receipts</b>", styles["Normal"]))
        story += [Paragraph(r, styles["Normal"]) for r in receipts]
    refunds = [f"KES {_money(r.amount)} paid back by {r.get_method_display()}: {r.reason}"
               for r in Refund.objects.filter(encounter=encounter).order_by("paid_at")]
    if refunds:
        story.append(Paragraph("<b>Refunds</b>", styles["Normal"]))
        story += [Paragraph(r, styles["Normal"]) for r in refunds]
    doc.build(story)
    return buffer.getvalue()
