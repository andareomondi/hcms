import re
from django.conf import settings
"""
Every staff rule that changes state lives here. Views call these functions; nothing else
writes staff records. Each change writes an audit row through core.audit.log_action.
"""
from django.contrib.auth.hashers import make_password
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

import rules
from core.audit import log_action
from rules import Cap, Role

from .models import Department, EmployeeIdCounter, RegistrationRequest, RoleAssignment, StaffMember, User
from .permissions import has_capability


class RegistrationClosed(Exception):
    pass


# ---------------------------------------------------------------------------
# Login routing
# ---------------------------------------------------------------------------

def post_login_destination(user):
    """Clinical roles go straight to the clock-in page. Everyone else lands on Overview."""
    from .permissions import clocks_in
    if clocks_in(user):
        return reverse("clocking:clock_in")
    if user.is_superuser or hasattr(user, "staff_profile"):
        return reverse("dashboards:overview")
    return reverse("staff:no_profile")


# ---------------------------------------------------------------------------
# Placement rules
# ---------------------------------------------------------------------------

def validate_role_placement(role, department):
    if not rules.role_allowed_in_department_kind(role, department.kind):
        raise ValidationError(
            f"{rules.role_label(role)} cannot be placed in {department.name} "
            f"({rules.department_kind_label(department.kind)} department)."
        )


# ---------------------------------------------------------------------------
# Employee IDs: EMP-<role code>-<number>, one counter for everyone
# ---------------------------------------------------------------------------

def next_employee_id(role):
    code = rules.role_code(role)
    with transaction.atomic():
        EmployeeIdCounter.objects.get_or_create(key="global")
        counter = EmployeeIdCounter.objects.select_for_update().get(key="global")
        counter.value += 1
        counter.save(update_fields=["value"])
    return f"EMP-{code}-{counter.value:04d}"


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

NATIONAL_ID_PATTERN = re.compile(r"^\d{6,9}$")


def submit_registration(*, email, first_name, last_name, password, national_id="", ip=None):
    """
    Creates a pending request. Returns nothing a caller could use to learn whether
    an email already has an account: the response is the same either way.
    """
    if not (settings.ALLOW_STAFF_REGISTRATION and rules.registration_open()):
        raise RegistrationClosed()
    email = email.strip().lower()
    if User.objects.filter(email=email).exists() or \
            RegistrationRequest.objects.filter(email=email, status="PENDING").exists():
        return None
    national_id = (national_id or "").strip()
    if not NATIONAL_ID_PATTERN.match(national_id):
        raise ValidationError("Enter a valid national ID number (6 to 9 digits).")
    from core.field_crypto import encrypt_text
    req = RegistrationRequest.objects.create(
        email=email, first_name=first_name.strip(), last_name=last_name.strip(),
        password_hash=make_password(password), submitted_ip=ip,
        national_id_enc=encrypt_text(national_id),
    )
    log_action(None, "staff.registration_requested", req, {"email": email})
    return req


def approve_request(req, *, approver, roles, primary_department, extra_departments=(),
                    starts_on=None, ends_on=None):
    """
    Turns a pending request into an active account. The first role in `roles` is the
    primary role and sets the employee ID prefix. Every role is checked against the
    primary department before anything is written.
    """
    if not has_capability(approver, Cap.STAFF_APPROVE):
        raise PermissionDenied("You cannot approve registrations.")
    if not roles:
        raise ValidationError("Assign at least one role.")
    if Role.ADMIN in roles and not approver.is_superuser:
        raise PermissionDenied("Only a superuser can create administrator accounts.")
    for role in roles:
        validate_role_placement(role, primary_department)
    starts_on = starts_on or timezone.localdate()

    with transaction.atomic():
        req = RegistrationRequest.objects.select_for_update().get(pk=req.pk)
        if req.status != "PENDING":
            raise ValidationError("This request has already been reviewed.")
        if User.objects.filter(email=req.email).exists():
            raise ValidationError("An account with this email already exists.")

        user = User.objects.create_user(email=req.email, first_name=req.first_name, last_name=req.last_name)
        user.password = req.password_hash       # hash from the applicant, never the raw password
        user.save(update_fields=["password"])

        approver_profile = getattr(approver, "staff_profile", None) if approver.is_authenticated else None
        staff = StaffMember.objects.create(
            user=user,
            national_id_enc=req.national_id_enc,
            employee_id=next_employee_id(roles[0]),
            primary_department=primary_department,
            approved_by_name=approver.get_full_name(),
            approved_by_employee_id=approver_profile.employee_id if approver_profile else "",
        )
        staff.departments.set([primary_department, *extra_departments])

        for role in roles:
            RoleAssignment.objects.create(
                staff=staff, role=role, starts_on=starts_on, ends_on=ends_on,
                granted_by_name=approver.get_full_name(),
                granted_by_employee_id=approver_profile.employee_id if approver_profile else "",
            )

        req.status = "APPROVED"
        req.reviewed_at = timezone.now()
        req.reviewed_by = approver
        req.created_user = user
        req.password_hash = ""
        req.national_id_enc = ""
        req.save(update_fields=["status", "reviewed_at", "reviewed_by", "created_user", "password_hash",
                                "national_id_enc"])

    log_action(approver, "staff.approved", staff, {"roles": roles, "employee_id": staff.employee_id})
    from notifications.services import notify
    notify([user], rules.NotifKind.ACCOUNT_APPROVED,
           f"Your account has been approved. Your employee ID is {staff.employee_id}.",
           link="/clocking/")
    return staff


def decline_request(req, *, approver, reason):
    if not has_capability(approver, Cap.STAFF_APPROVE):
        raise PermissionDenied("You cannot decline registrations.")
    if not reason.strip():
        raise ValidationError("A reason is required to decline a request.")
    req.status = "DECLINED"
    req.reviewed_at = timezone.now()
    req.reviewed_by = approver
    req.decline_reason = reason.strip()
    req.password_hash = ""
    req.national_id_enc = ""
    req.save(update_fields=["status", "reviewed_at", "reviewed_by", "decline_reason", "password_hash",
                            "national_id_enc"])
    log_action(approver, "staff.declined", req, {"reason": reason.strip()})
    return req


# ---------------------------------------------------------------------------
# Roles
# ---------------------------------------------------------------------------

def grant_role(staff, *, role, starts_on, ends_on=None, granter, confirmed_by=None):
    """A role change needs a second, different person who can assign roles (decision: two-person control)."""
    if not has_capability(granter, Cap.STAFF_ASSIGN_ROLES):
        raise PermissionDenied("You cannot assign roles.")
    if confirmed_by is None or confirmed_by.pk == granter.pk:
        raise ValidationError("A role change needs a second approver who is not the person granting it.")
    if not has_capability(confirmed_by, Cap.STAFF_ASSIGN_ROLES):
        raise PermissionDenied("The second approver cannot assign roles.")
    if role == Role.ADMIN and not granter.is_superuser:
        raise PermissionDenied("Only a superuser can grant the administrator role.")
    if role == Role.ADMIN and not confirmed_by.is_superuser:
        raise PermissionDenied("The second approver for an administrator role must be a superuser.")
    if ends_on and ends_on < starts_on:
        raise ValidationError("The end date is before the start date.")
    validate_role_placement(role, staff.primary_department)
    profile = getattr(granter, "staff_profile", None)
    assignment = RoleAssignment.objects.create(
        staff=staff, role=role, starts_on=starts_on, ends_on=ends_on,
        granted_by_name=granter.get_full_name(),
        granted_by_employee_id=profile.employee_id if profile else "",
    )
    confirmer_profile = getattr(confirmed_by, "staff_profile", None)
    log_action(granter, "staff.role_granted", staff, {
        "role": role, "starts_on": str(starts_on), "ends_on": str(ends_on) if ends_on else None,
        "second_approver": confirmer_profile.employee_id if confirmer_profile else str(confirmed_by)})
    return assignment


def revoke_role(assignment, *, actor, reason):
    if not has_capability(actor, Cap.STAFF_ASSIGN_ROLES):
        raise PermissionDenied("You cannot remove roles.")
    if not reason.strip():
        raise ValidationError("A reason is required to remove a role.")
    assignment.revoked_at = timezone.now()
    assignment.save(update_fields=["revoked_at"])
    log_action(actor, "staff.role_revoked", assignment.staff,
               {"role": assignment.role, "reason": reason.strip()})
    return assignment


# ---------------------------------------------------------------------------
# Deactivation and reactivation
# ---------------------------------------------------------------------------

def deactivate_staff(staff, *, actor, reason):
    if not has_capability(actor, Cap.STAFF_DEACTIVATE):
        raise PermissionDenied("You cannot deactivate staff.")
    if not reason.strip():
        raise ValidationError("A reason is required to deactivate.")
    from clocking.services import close_open_session_for_staff

    with transaction.atomic():
        now = timezone.now()
        staff.user.is_active = False
        staff.user.save(update_fields=["is_active"])
        staff.deactivated_at = now
        staff.deactivation_reason = reason.strip()
        staff.save(update_fields=["deactivated_at", "deactivation_reason"])
        staff.role_assignments.filter(revoked_at__isnull=True).update(revoked_at=now)
        from access.models import AuthorisedBrowser
        AuthorisedBrowser.objects.filter(user=staff.user).exclude(
            status=AuthorisedBrowser.REVOKED).update(status=AuthorisedBrowser.REVOKED, revoked_at=now)
        close_open_session_for_staff(staff, reason="Account deactivated")
    log_action(actor, "staff.deactivated", staff, {"reason": reason.strip()})
    return staff


def reactivate_staff(staff, *, actor, reason):
    if not has_capability(actor, Cap.STAFF_REACTIVATE):
        raise PermissionDenied("You cannot reactivate staff.")
    if not reason.strip():
        raise ValidationError("A reason is required to reactivate.")
    staff.user.is_active = True
    staff.user.save(update_fields=["is_active"])
    staff.deactivated_at = None
    staff.deactivation_reason = ""
    staff.save(update_fields=["deactivated_at", "deactivation_reason"])
    log_action(actor, "staff.reactivated", staff, {"reason": reason.strip()})
    return staff
