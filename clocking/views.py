from core.pagination import keep_query, paginate
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

import rules
from core.audit import log_action
from rules import Cap
from staff.decorators import capability_required
from staff.permissions import current_assignments, has_capability

from . import services
from .forms import LocationForm
from .models import CapacityFlag, Location, ShiftSession
from .services import present_count


def _staff_or_403(request):
    try:
        return request.user.staff_profile
    except Exception:
        raise PermissionDenied


def _clocking_roles(staff):
    import rules
    roles = []
    for assignment in current_assignments(staff):
        if Cap.SHIFT_CLOCK in rules.capabilities_for(assignment.role) and assignment.role not in roles:
            roles.append(assignment.role)
    return roles


def _error_text(exc):
    return " ".join(exc.messages) if isinstance(exc, ValidationError) else str(exc)


@capability_required(Cap.SHIFT_CLOCK)
@require_http_methods(["GET", "POST"])
def clock_in_view(request):
    staff = _staff_or_403(request)
    full_result = None
    if request.method == "POST":
        action = request.POST.get("action")
        open_session = ShiftSession.objects.filter(staff=staff, status="OPEN").first()
        try:
            if action == "clock_in":
                location = get_object_or_404(Location, pk=request.POST.get("location"), is_active=True)
                services.clock_in(staff, role=request.POST.get("role"), location=location)
                messages.success(request, f"Clocked in at {location.name}.")
                return redirect("clocking:clock_in")
            if action == "move" and open_session:
                location = get_object_or_404(Location, pk=request.POST.get("location"), is_active=True)
                services.move(open_session, location=location)
                messages.success(request, f"Moved to {location.name}.")
                return redirect("clocking:clock_in")
            if action == "clock_out" and open_session:
                services.clock_out(open_session)
                messages.success(request, "Clocked out.")
                return redirect("clocking:clock_in")
            raise ValidationError("Choose a location and a role.")
        except services.CapacityFull as full:
            full_result = full
            messages.error(request, f"{full} Choose another location below. Admins have been told.")
        except ValidationError as exc:
            messages.error(request, _error_text(exc))

    open_session = ShiftSession.objects.filter(staff=staff, status="OPEN").first()
    current_stay = (open_session.stays.filter(to_at__isnull=True).select_related("location").first()
                    if open_session else None)
    locations = (Location.current.filter(department__in=staff.departments.all(), is_active=True)
                 .select_related("site", "department", "level").order_by("site__code", "code"))
    rows = [{"location": loc, "present": services.present_count(loc),
             "free": loc.capacity - services.present_count(loc)} for loc in locations]
    roles = [{"code": r, "label": rules.role_label(r)} for r in _clocking_roles(staff)]
    return render(request, "clocking/clock_in.html", {
        "staff": staff, "open_session": open_session, "current_stay": current_stay,
        "rows": rows, "roles": roles, "full_result": full_result,
    })


@login_required(login_url="staff:login")
def board_view(request):
    sessions = (ShiftSession.objects.filter(status="OPEN")
                .select_related("staff__user", "staff__primary_department"))
    cards = []
    for session in sessions:
        stay = session.stays.filter(to_at__isnull=True).select_related("location").first()
        cards.append({"session": session, "stay": stay})
    my_session = ShiftSession.objects.filter(staff=getattr(request.user, "staff_profile", None),
                                             status="OPEN").first() if hasattr(request.user, "staff_profile") else None
    loads = [{"location": loc, "present": present_count(loc), "capacity": loc.capacity}
             for loc in Location.objects.filter(is_active=True).order_by("name")]
    return render(request, "clocking/board.html", {"cards": cards, "my_session": my_session, "loads": loads})


@capability_required(Cap.DASHBOARD_ADMIN)
def overtime_csv(request):
    import csv
    from django.http import HttpResponse
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="overtime-30-days.csv"'
    writer = csv.writer(response)
    writer.writerow(["Role", "Shifts", "Hours", "Overtime hours"])
    for row in services.overtime_rows(days=30):
        writer.writerow([row["role"], row["shifts"], row["hours"], row["overtime"]])
    return response


@capability_required(Cap.LOCATIONS_MANAGE)
def location_list(request):
    locations = paginate(request, Location.current.select_related("site", "department", "level").order_by("site__code", "code"),
                         "locations_page")
    flags = paginate(request, CapacityFlag.objects.select_related("location", "staff__user"), "flags_page")
    return render(request, "clocking/locations.html",
                  {"locations": locations, "flags": flags, "keep": keep_query(request)})


@capability_required(Cap.LOCATIONS_MANAGE)
@require_http_methods(["GET", "POST"])
def location_form(request, pk=None):
    instance = get_object_or_404(Location, pk=pk) if pk else None
    form = LocationForm(request.POST or None, instance=instance)
    if request.method == "POST" and form.is_valid():
        if instance is None:
            location = form.save()
            log_action(request.user, "locations.saved", location, {"code": location.code, "capacity": location.capacity})
        else:
            try:
                location = services.revise_location(instance, form.cleaned_data, request.user)
            except ValidationError as exc:
                form.add_error(None, " ".join(exc.messages))
                return render(request, "clocking/location_form.html", {"form": form, "instance": instance})
        messages.success(request, "Location saved.")
        return redirect("clocking:locations")
    return render(request, "clocking/location_form.html", {"form": form, "instance": instance})
