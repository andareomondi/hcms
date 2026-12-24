"""
After-birth report (PDF), ported from v1 (main: maternity/report.py) and adapted to the rebuild's models.
One document for the mother's file: the pregnancy, the delivery, each newborn with vitals at birth,
the newborn's vaccination schedule, and the delivery charge.
Not ported: the labour-stay and doctor sign-off sections, which the rebuild does not model yet.
"""
from io import BytesIO
from xml.sax.saxutils import escape

from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from patients import services as patient_services


def _table(rows, widths=None):
    t = Table(rows, colWidths=widths or [55 * mm, 115 * mm])
    t.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
        ("BACKGROUND", (0, 0), (0, -1), colors.whitesmoke),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
    ]))
    return t


def _fmt(value, suffix=""):
    if value is None or value == "":
        return "Not recorded"
    return f"{value}{suffix}"


def _local(dt):
    return timezone.localtime(dt).strftime("%Y-%m-%d %H:%M") if dt else "Not recorded"


def build_after_birth_report(pregnancy):
    """`pregnancy` must have a delivery. Returns the PDF bytes."""
    styles = getSampleStyleSheet()
    h = styles["Heading2"]
    body = styles["BodyText"]
    story = []

    delivery = pregnancy.delivery
    mother = pregnancy.patient
    profile = patient_services.current_profile(mother)
    mother_name = f"{profile.first_name} {profile.last_name}".strip() if profile else mother.hospital_number
    newborns = list(delivery.newborns.select_related("patient").order_by("birth_order"))
    today = timezone.localdate()

    story.append(Paragraph("After-Birth Report", styles["Title"]))
    story.append(Paragraph(f"Generated {timezone.localtime():%Y-%m-%d %H:%M}. "
                           "No doctor sign-off is recorded in this system yet.", body))
    story.append(Spacer(1, 6 * mm))

    # 1. Mother
    story.append(Paragraph("1. Mother", h))
    story.append(_table([
        ["Name", escape(mother_name)],
        ["Hospital number", mother.hospital_number],
        ["Gravida / parity", f"G{pregnancy.gravida} P{pregnancy.parity}"],
        ["Last menstrual period", _fmt(pregnancy.lmp)],
        ["Estimated due date", _fmt(pregnancy.edd)],
        ["Risk factors", _fmt(pregnancy.risk_factors)],
    ]))
    story.append(Spacer(1, 4 * mm))

    # 2. Delivery
    story.append(Paragraph("2. Delivery", h))
    story.append(_table([
        ["Date and time of birth", _local(delivery.delivered_at)],
        ["Type of delivery", delivery.get_delivery_type_display()],
        ["Outcome", delivery.get_outcome_display()],
        ["Number of newborns", str(len(newborns))],
        ["Attendant", _fmt(delivery.attendant)],
        ["Complications", _fmt(delivery.complications)],
        ["Recorded by", str(delivery.recorded_by)],
        ["Recorded at", _local(delivery.recorded_at)],
    ]))
    story.append(Spacer(1, 4 * mm))

    # 3. Each newborn, with vitals at birth and the vaccination schedule
    story.append(Paragraph("3. Newborns and vitals at birth", h))
    for n in newborns:
        name = escape(n.temporary_name or "Temporary name")
        patient_no = n.patient.hospital_number if n.patient else "Not registered"
        story.append(Paragraph(f"Newborn {n.birth_order}: {name}", body))
        story.append(_table([
            ["Patient number", patient_no],
            ["Sex", n.get_sex_display()],
            ["Birth weight", _fmt(n.birth_weight_kg, " kg")],
            ["APGAR at 1 minute", _fmt(n.apgar_1)],
            ["APGAR at 5 minutes", _fmt(n.apgar_5)],
            ["Heart rate", _fmt(n.heart_rate_bpm, " bpm")],
            ["Respiratory rate", _fmt(n.respiratory_rate, " breaths/min")],
            ["Temperature", _fmt(n.temperature_c, " °C")],
            ["Oxygen saturation", _fmt(n.spo2_percent, " %")],
            ["Blood pressure", (f"{n.bp_systolic}/{n.bp_diastolic} mmHg"
                                if n.bp_systolic is not None and n.bp_diastolic is not None
                                else "Not recorded")],
            ["Length", _fmt(n.birth_length_cm, " cm")],
            ["Head circumference", _fmt(n.head_circumference_cm, " cm")],
        ]))
        story.append(Spacer(1, 3 * mm))

        story.append(Paragraph(f"4. Vaccinations: newborn {n.birth_order}", body))
        rows = [["Vaccine", "Due date", "Status"]]
        for v in n.vaccinations.order_by("due_date", "code"):
            if v.given_at:
                status_text = f"Given {timezone.localtime(v.given_at):%Y-%m-%d}"
            elif v.due_date < today:
                status_text = "OVERDUE"
            else:
                status_text = "Due"
            rows.append([v.name, v.due_date.isoformat(), status_text])
        if len(rows) == 1:
            rows.append(["No vaccinations scheduled", "", ""])
        story.append(_table(rows, widths=[70 * mm, 45 * mm, 55 * mm]))
        story.append(Spacer(1, 3 * mm))

    # 5. Billing for the delivery
    story.append(Paragraph("5. Billing", h))
    charge = delivery.charge
    if charge is None:
        story.append(Paragraph("No delivery charge is linked to this record.", body))
    else:
        story.append(_table([
            ["Item", charge.description],
            ["Amount (KES)", f"{charge.amount:,.2f}"],
            ["Status", charge.get_status_display()],
        ]))
    story.append(Spacer(1, 4 * mm))

    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm,
                            topMargin=18 * mm, bottomMargin=18 * mm, title="After-Birth Report")
    doc.build(story)
    return buffer.getvalue()
