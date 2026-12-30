from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render

from access.audit_actions import AuditAction
from core.audit import log_action

from . import keys
from .models import InstalledLicence


@login_required(login_url="staff:login")
def install(request):
    """The licence page. Every signed-in user sees the licence and its terms. Only the superuser can install a key."""
    public_key = keys.configured_public_key()
    error = None
    if request.method == "POST":
        if not request.user.is_superuser:
            raise PermissionDenied
        token = request.POST.get("token", "")
        if not public_key:
            error = "No licence public key is configured for this install (HCMS_LICENCE_PUBLIC_KEY)."
        else:
            try:
                licence = keys.verify_token(token, public_key)
            except keys.LicenceError as exc:
                error = str(exc)
            else:
                row = InstalledLicence.objects.create(token=token.strip(), hospital=licence.hospital,
                                                      expires=licence.expires, installed_by=request.user)
                log_action(request.user, AuditAction.LICENCE_INSTALLED, None,
                           {"description": f"Licence installed for {licence.hospital} until {licence.expires}, "
                                           f"record {row.pk}."})
                messages.success(request, f"Licence installed for {licence.hospital}.")
                return redirect("licence:install")
    status = keys.current_status()
    return render(request, "licence/install.html", {
        "status": status, "licence": status.licence, "error": error, "public_key_set": bool(public_key),
        "is_superuser": request.user.is_superuser,
        "history": InstalledLicence.objects.order_by("-installed_at")[:10] if request.user.is_superuser else [],
        "grace_days": keys.GRACE_DAYS, "warn_days": keys.WARN_DAYS,
    })
