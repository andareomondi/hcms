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
    """Superuser only. Installs a signed licence key. Every key ever installed is kept."""
    if not request.user.is_superuser:
        raise PermissionDenied
    public_key = keys.configured_public_key()
    error = None
    if request.method == "POST":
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
    return render(request, "licence/install.html", {
        "status": keys.current_status(), "error": error, "public_key_set": bool(public_key),
        "history": InstalledLicence.objects.order_by("-installed_at")[:10],
    })
