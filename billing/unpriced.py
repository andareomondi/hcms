"""
Catalogue items with no price. Ordering or dispensing refuses these until a price is linked (see
pharmacy.services.dispense). Nothing here sets a price: it only lists what still needs one.
"""
from django.urls import reverse

from rules import Cap


def _rows():
    from lab.models import LabPanel, TestCatalogue
    from pharmacy.models import Medicine
    from radiology.models import ImagingProcedure
    from surgery.models import SurgicalProcedure
    from wards.models import BedType

    specs = [
        ("Medicine", Medicine, "pharmacy:stock", Cap.PHARMACY_CATALOGUE, True),
        ("Laboratory test", TestCatalogue, "lab:catalogue", Cap.LAB_CATALOGUE, False),
        ("Laboratory panel", LabPanel, "lab:catalogue", Cap.LAB_CATALOGUE, False),
        ("Imaging procedure", ImagingProcedure, "radiology:catalogue", Cap.RADIOLOGY_CATALOGUE, False),
        ("Surgical procedure", SurgicalProcedure, "surgery:catalogue", Cap.SURGERY_CATALOGUE, False),
        ("Bed type", BedType, "wards:setup", Cap.WARD_CONFIGURE, False),
    ]
    for kind, model, url, cap, editable_by_id in specs:
        qs = model.objects.filter(price_item__isnull=True)
        if any(f.name == "active" for f in model._meta.get_fields()):
            qs = qs.filter(active=True)
        for obj in qs.order_by("pk")[:500]:
            edit = reverse(url)
            if editable_by_id:
                edit = f"{edit}?edit={obj.pk}"
            yield {"kind": kind, "label": str(obj), "edit_url": edit, "cap": cap}


def unpriced_items():
    return list(_rows())
