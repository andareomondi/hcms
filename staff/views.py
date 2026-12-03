from datetime import timedelta

from core.pagination import keep_query, paginate
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

import rules
from core.audit import log_action
from rules import Cap

from .decorators import capability_required
from .ratelimit import too_many_attempts

REGISTER_ATTEMPT_LIMIT = 5  # per address, per hour
from access.services import AccessError, check_login_browser

from .forms import ApproveForm, GrantRoleForm, LoginForm, ReasonForm, RegistrationForm
from .models import RegistrationRequest, RoleAssignment, StaffMember
from .permissions import current_assignments, has_capability
from .services import (RegistrationClosed, approve_request, decline_request, deactivate_staff, grant_role,
                       post_login_destination, reactivate_staff, revoke_role, submit_registration)

def registration_is_open():
    """Both must agree: the server switch (ALLOW_STAFF_REGISTRATION) and the rules switch (REGISTRATION)."""
    return bool(settings.ALLOW_STAFF_REGISTRATION) and rules.registration_open()


def _message_text(exc):
    return " ".join(exc.messages) if isinstance(exc, ValidationError) else str(exc)


@require_http_methods(["GET", "POST"])
def login_view(request):
    """Password, then the browser check. The second factor (email code) is the access app's OTP page."""
    # A signed-in user who posts here is checked as a new sign-in, so a second person on the same
    # browser is refused and audited rather than silently redirected.
    if request.user.is_authenticated and request.method == "GET":
        return redirect(post_login_destination(request.user))
    form = LoginForm(request.POST or None)
    failed = False
    refused = None
    if request.method == "POST" and form.is_valid():
        user = authenticate(request, email=form.cleaned_data["email"].lower(),
                            password=form.cleaned_data["password"])
        if user is None:
            failed = True
        else:
            try:
                check_login_browser(request, user)
            except AccessError as exc:
                refused = str(exc)
            else:
                login(request, user, backend="django.contrib.auth.backends.ModelBackend")
                log_action(user, "staff.signed_in")
                return redirect(post_login_destination(user))
    return render(request, "registration/login.html", {
        "form": form, "failed": failed, "refused": refused, "registration_open": registration_is_open(),
    })


@require_http_methods(["POST"])
def logout_view(request):
    if request.user.is_authenticated:
        log_action(request.user, "staff.signed_out")
    logout(request)
    return redirect("staff:login")


def no_profile(request):
    return render(request, "staff/no_profile.html")


@require_http_methods(["GET", "POST"])
def profile_view(request):
    try:
        staff = request.user.staff_profile
    except Exception:
        staff = None
    from .forms import StyledPasswordChangeForm
    password_form = StyledPasswordChangeForm(request.user, request.POST or None)
    if request.method == "POST" and password_form.is_valid():
        user = password_form.save()
        update_session_auth_hash(request, user)
        log_action(user, "staff.password_changed")
        messages.success(request, "Your password has been changed.")
        return redirect("staff:profile")
    roles = list(current_assignments(staff).values_list("role", flat=True)) if staff else []
    shifts = []
    if staff:
        from clocking.models import ShiftSession
        shifts = ShiftSession.objects.filter(staff=staff).order_by("-started_at")[:20]
    from access.models import AuthorisedBrowser
    browsers = AuthorisedBrowser.objects.filter(user=request.user, status=AuthorisedBrowser.ACTIVE).order_by("-approved_at")
    return render(request, "staff/profile.html", {
        "staff": staff,
        "roles": [rules.role_label(r) for r in roles],
        "departments": staff.departments.all() if staff else [],
        "password_form": password_form,
        "shifts": shifts,
        "browsers": browsers,
    })


def _staff_csv(request, queryset):
    """Staff list export. Exporting personal data is audited."""
    import csv
    from django.http import HttpResponse
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="staff-{timezone.localdate()}.csv"'
    writer = csv.writer(response)
    writer.writerow(["employee_id", "first_name", "last_name", "email", "primary_department", "active"])
    rows = 0
    for member in queryset.iterator():
        rows += 1
        writer.writerow([member.employee_id, member.user.first_name, member.user.last_name, member.user.email,
                         member.primary_department.name if member.primary_department else "",
                         "yes" if member.user.is_active else "no"])
    log_action(request.user, "STAFF_EXPORTED", detail={"rows": rows})
    return response


# ---------------------------------------------------------------------------
# Self-registration (open only while the rules allow it)
# ---------------------------------------------------------------------------

@require_http_methods(["GET", "POST"])
def register_view(request):
    if not registration_is_open():
        return render(request, "staff/register_closed.html")
    ip = request.META.get("REMOTE_ADDR") or "unknown"
    if request.method == "POST":
        # Honeypot: a hidden field real people never fill. A bot that does gets the same success page
        # and nothing is created.
        if request.POST.get("website", ""):
            log_action(None, "registration.honeypot", detail={"description": f"Hidden field filled from {ip}. Nothing created.", "ip": ip})
            return redirect("staff:register_done")
        if too_many_attempts(f"register:{ip}", limit=REGISTER_ATTEMPT_LIMIT, window_seconds=3600):
            log_action(None, "registration.rate_limited", detail={"description": f"Too many registration attempts from {ip}.", "ip": ip})
            return HttpResponse("Too many attempts. Please try again later.", status=429, content_type="text/plain")
    form = RegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            submit_registration(
                national_id=form.cleaned_data["national_id"],
                email=form.cleaned_data["email"],
                first_name=form.cleaned_data["first_name"],
                last_name=form.cleaned_data["last_name"],
                password=form.cleaned_data["password1"],
                ip=request.META.get("REMOTE_ADDR"),
            )
        except RegistrationClosed:
            return render(request, "staff/register_closed.html")
        return redirect("staff:register_done")
    return render(request, "staff/register.html", {"form": form, "password_min": rules.password_min_length()})


def register_done(request):
    return render(request, "staff/register_done.html")


# ---------------------------------------------------------------------------
# Administration: request queue, review, staff directory, changes to a person
# ---------------------------------------------------------------------------

@capability_required(Cap.STAFF_APPROVE)
def queue_view(request):
    status = request.GET.get("status", "PENDING")
    if status not in dict(RegistrationRequest.STATUS):
        status = "PENDING"
    counts = {code: RegistrationRequest.objects.filter(status=code).count() for code, _ in RegistrationRequest.STATUS}
    rows = paginate(request, RegistrationRequest.objects.filter(status=status))
    return render(request, "staff/queue.html", {"rows": rows, "status": status, "counts": counts,
                                                "statuses": RegistrationRequest.STATUS, "keep": keep_query(request)})


@capability_required(Cap.STAFF_APPROVE)
@require_http_methods(["GET", "POST"])
def review_view(request, pk):
    req = get_object_or_404(RegistrationRequest, pk=pk)
    approve_form = ApproveForm(request.POST if request.method == "POST" and "approve" in request.POST else None,
                               initial={"starts_on": timezone.localdate()})
    decline_form = ReasonForm(request.POST if request.method == "POST" and "decline" in request.POST else None,
                              prefix="decline")
    if req.status != "PENDING":
        return render(request, "staff/review.html", {"req": req, "approve_form": None, "decline_form": None})
    if request.method == "POST":
        try:
            if "decline" in request.POST and decline_form.is_valid():
                decline_request(req, approver=request.user, reason=decline_form.cleaned_data["reason"])
                messages.success(request, "Request declined.")
                return redirect("staff:queue")
            if "approve" in request.POST and approve_form.is_valid():
                d = approve_form.cleaned_data
                staff = approve_request(req, approver=request.user, roles=d["roles"],
                                        primary_department=d["primary_department"],
                                        extra_departments=d["extra_departments"],
                                        starts_on=d["starts_on"], ends_on=d["ends_on"])
                messages.success(request, f"Approved. Employee ID {staff.employee_id}.")
                return redirect("staff:detail", pk=staff.pk)
            messages.error(request, "Check the form and try again.")
        except (PermissionDenied, ValidationError) as exc:
            messages.error(request, _message_text(exc))
    return render(request, "staff/review.html", {"req": req, "approve_form": approve_form,
                                                 "decline_form": decline_form})


@capability_required(Cap.STAFF_ASSIGN_ROLES)
def staff_list(request):
    qs = StaffMember.objects.select_related("user", "primary_department").order_by("employee_id")
    if request.GET.get("format") == "csv":
        return _staff_csv(request, qs)
    staff = paginate(request, qs)
    from django.db.models import Count
    dept_counts = list(StaffMember.objects.filter(deactivated_at__isnull=True)
                       .values("primary_department__name").annotate(n=Count("id")).order_by("-n"))
    return render(request, "staff/list.html", {"staff": staff, "keep": keep_query(request),
                                               "dept_labels": [d["primary_department__name"] or "None" for d in dept_counts],
                                               "dept_values": [d["n"] for d in dept_counts]})


@capability_required(Cap.STAFF_ASSIGN_ROLES)
@require_http_methods(["GET", "POST"])
def staff_detail(request, pk):
    member = get_object_or_404(StaffMember.objects.select_related("user", "primary_department"), pk=pk)
    grant_form = GrantRoleForm(request.POST if request.method == "POST" and "grant" in request.POST else None)
    reason_form = ReasonForm(request.POST or None, prefix="reason")
    if request.method == "POST":
        try:
            if "grant" in request.POST and grant_form.is_valid():
                d = grant_form.cleaned_data
                second = StaffMember.objects.select_related("user").filter(employee_id=d["second_approver"].strip()).first()
                if second is None:
                    grant_form.add_error("second_approver", "No staff member has that employee ID.")
                else:
                    try:
                        grant_role(member, role=d["role"], starts_on=d["starts_on"], ends_on=d["ends_on"] or None,
                                   granter=request.user, confirmed_by=second.user)
                        messages.success(request, "Role granted.")
                        return redirect("staff:detail", pk=member.pk)
                    except (ValidationError, PermissionDenied) as exc:
                        grant_form.add_error(None, " ".join(getattr(exc, "messages", [str(exc)])))
            if "revoke" in request.POST and reason_form.is_valid():
                assignment = get_object_or_404(RoleAssignment, pk=request.POST["revoke"], staff=member)
                revoke_role(assignment, actor=request.user, reason=reason_form.cleaned_data["reason"])
                messages.success(request, "Role removed.")
                return redirect("staff:detail", pk=member.pk)
            if "deactivate" in request.POST and reason_form.is_valid():
                deactivate_staff(member, actor=request.user, reason=reason_form.cleaned_data["reason"])
                messages.success(request, "Account deactivated.")
                return redirect("staff:detail", pk=member.pk)
            if "reactivate" in request.POST and reason_form.is_valid():
                reactivate_staff(member, actor=request.user, reason=reason_form.cleaned_data["reason"])
                messages.success(request, "Account reactivated.")
                return redirect("staff:detail", pk=member.pk)
            if request.POST and not any(k in request.POST for k in ("grant", "revoke", "deactivate", "reactivate")):
                raise ValidationError("Unknown action.")
            messages.error(request, "Check the form and try again. A reason is needed for this change.")
        except (PermissionDenied, ValidationError) as exc:
            messages.error(request, _message_text(exc))
    from .forms import StaffDocumentForm
    from .models import StaffDocument
    doc_form = StaffDocumentForm(request.POST if request.method == "POST" and "document" in request.POST else None,
                                 request.FILES or None)
    if request.method == "POST" and "document" in request.POST and doc_form.is_valid():
        doc = doc_form.save(commit=False)
        doc.staff = member
        doc.uploaded_by = request.user
        doc.save()
        log_action(request.user, "STAFF_DOCUMENT_UPLOADED", member, {"kind": doc.kind, "title": doc.title})
        messages.success(request, "Document uploaded.")
        return redirect("staff:detail", pk=member.pk)
    return render(request, "staff/detail.html", {
        "documents": member.documents.all(),
        "doc_form": doc_form,
        "today_plus_60": timezone.localdate() + timedelta(days=60),
        "member": member,
        "assignments": paginate(request, member.role_assignments.all(), "assignments_page"),
        "keep": keep_query(request),
        "grant_form": grant_form,
        "reason_form": reason_form,
        "can_reactivate": has_capability(request.user, Cap.STAFF_REACTIVATE),
        "can_deactivate": has_capability(request.user, Cap.STAFF_DEACTIVATE),
        "can_assign": has_capability(request.user, Cap.STAFF_ASSIGN_ROLES),
    })


@capability_required(Cap.STAFF_ASSIGN_ROLES)
def document_download(request, pk):
    """Streams a staff document. Each download is audited."""
    from django.http import FileResponse
    from .models import StaffDocument
    doc = get_object_or_404(StaffDocument.objects.select_related("staff"), pk=pk)
    log_action(request.user, "STAFF_DOCUMENT_VIEWED", doc.staff, {"title": doc.title})
    return FileResponse(doc.file.open("rb"), as_attachment=True, filename=doc.file.name.rsplit("/", 1)[-1])

