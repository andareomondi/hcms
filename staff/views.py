import secrets
from datetime import datetime, timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, get_user_model, login, logout, update_session_auth_hash
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.mail import send_mail
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

import rules
from core.audit import log_action
from rules import Cap

from .decorators import capability_required
from .forms import ApproveForm, GrantRoleForm, LoginForm, OtpForm, ReasonForm, RegistrationForm
from .models import RegistrationRequest, RoleAssignment, StaffMember
from .permissions import current_assignments, has_capability
from .services import (RegistrationClosed, approve_request, decline_request, deactivate_staff, grant_role,
                       post_login_destination, reactivate_staff, revoke_role, submit_registration)

OTP_MAX_ATTEMPTS = 5
OTP_RESEND_WAIT = timedelta(seconds=30)


def _message_text(exc):
    return " ".join(exc.messages) if isinstance(exc, ValidationError) else str(exc)


# ---------------------------------------------------------------------------
# Sign-in: password, then an email code (the second factor stays)
# ---------------------------------------------------------------------------

def _new_code():
    return f"{secrets.randbelow(10**6):06d}"


def _send_code(request, user):
    code = _new_code()
    request.session["otp"] = {
        "user_id": user.pk,
        "hash": make_password(code),
        "expires": (timezone.now() + timedelta(minutes=rules.otp_minutes())).isoformat(),
        "attempts": 0,
        "sent_at": timezone.now().isoformat(),
    }
    send_mail(
        subject="Your HCMS sign-in code",
        message=f"Your sign-in code is {code}. It expires in {rules.otp_minutes()} minutes.",
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[user.email],
    )


@require_http_methods(["GET", "POST"])
def login_view(request):
    if request.user.is_authenticated:
        return redirect(post_login_destination(request.user))
    form = LoginForm(request.POST or None)
    failed = False
    if request.method == "POST" and form.is_valid():
        user = authenticate(request, username=form.cleaned_data["email"].lower(),
                            password=form.cleaned_data["password"])
        if user is None:
            failed = True
        else:
            _send_code(request, user)
            return redirect("staff:otp")
    return render(request, "registration/login.html", {
        "form": form, "failed": failed, "registration_open": rules.registration_open(),
    })


@require_http_methods(["GET", "POST"])
def otp_view(request):
    pending = request.session.get("otp")
    if not pending:
        return redirect("staff:login")
    form = OtpForm(request.POST or None)
    error = None
    if request.method == "POST" and form.is_valid():
        if timezone.now().isoformat() > pending["expires"]:
            request.session.pop("otp", None)
            messages.error(request, "That code has expired. Sign in again.")
            return redirect("staff:login")
        if pending["attempts"] >= OTP_MAX_ATTEMPTS:
            request.session.pop("otp", None)
            messages.error(request, "Too many attempts. Sign in again.")
            return redirect("staff:login")
        if check_password(form.cleaned_data["code"], pending["hash"]):
            user = get_user_model().objects.get(pk=pending["user_id"])
            request.session.pop("otp", None)
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            log_action(user, "staff.signed_in")
            return redirect(post_login_destination(user))
        pending["attempts"] += 1
        request.session["otp"] = pending
        error = "That code is not correct."
    return render(request, "staff/otp.html", {"form": form, "error": error})


@require_http_methods(["POST"])
def otp_resend_view(request):
    pending = request.session.get("otp")
    if not pending:
        return redirect("staff:login")
    sent_at = datetime.fromisoformat(pending["sent_at"])
    if timezone.now() - sent_at < OTP_RESEND_WAIT:
        messages.error(request, "Please wait a moment before asking for a new code.")
        return redirect("staff:otp")
    user = get_user_model().objects.get(pk=pending["user_id"])
    _send_code(request, user)
    messages.success(request, "A new code has been sent to your email.")
    return redirect("staff:otp")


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
    return render(request, "staff/profile.html", {
        "staff": staff,
        "roles": [rules.role_label(r) for r in roles],
        "departments": staff.departments.all() if staff else [],
        "password_form": password_form,
    })


# ---------------------------------------------------------------------------
# Self-registration (open only while the rules allow it)
# ---------------------------------------------------------------------------

@require_http_methods(["GET", "POST"])
def register_view(request):
    if not rules.registration_open():
        return render(request, "staff/register_closed.html")
    form = RegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            submit_registration(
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
    rows = RegistrationRequest.objects.filter(status=status)
    return render(request, "staff/queue.html", {"rows": rows, "status": status, "counts": counts,
                                                "statuses": RegistrationRequest.STATUS})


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
    staff = StaffMember.objects.select_related("user", "primary_department").order_by("employee_id")
    return render(request, "staff/list.html", {"staff": staff})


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
                grant_role(member, role=d["role"], starts_on=d["starts_on"], ends_on=d["ends_on"] or None,
                           granter=request.user)
                messages.success(request, "Role granted.")
                return redirect("staff:detail", pk=member.pk)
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
    return render(request, "staff/detail.html", {
        "member": member,
        "assignments": member.role_assignments.all(),
        "grant_form": grant_form,
        "reason_form": reason_form,
        "can_reactivate": has_capability(request.user, Cap.STAFF_REACTIVATE),
        "can_deactivate": has_capability(request.user, Cap.STAFF_DEACTIVATE),
        "can_assign": has_capability(request.user, Cap.STAFF_ASSIGN_ROLES),
    })
