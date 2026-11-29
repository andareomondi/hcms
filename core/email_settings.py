"""Superuser page: the mail account password (encrypted), a status panel and a test send."""
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

import rules
from core import mail
from core.audit import log_action
from core.forms_email import EmailPasswordForm


@login_required
@require_http_methods(["GET", "POST"])
def email_settings_view(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    message = error = None
    form = EmailPasswordForm()
    if request.method == "POST":
        action = request.POST.get("action", "")
        if action == "save_password":
            form = EmailPasswordForm(request.POST)
            if form.is_valid():
                try:
                    mail.store_password(form.cleaned_data["password"], request.user)
                except mail.EmailConfigError as exc:
                    error = str(exc)
                else:
                    log_action(request.user, "email.password_saved",
                               detail={"description": "Mail account password saved (encrypted)."})
                    message = "Password saved. It is stored encrypted and is not shown again."
                    form = EmailPasswordForm()
        elif action == "test":
            mode, reason = mail.mode_in_effect()
            try:
                mail.send("HCMS test email", "This is a test message from HCMS. Delivery is working.",
                          [request.user.email])
            except Exception as exc:  # the reason is shown to the superuser, nothing is hidden
                error = f"The test email could not be sent: {exc}"
            else:
                message = f"Test email sent to {request.user.email}. {reason}"
            log_action(request.user, "email.test_sent",
                       detail={"description": f"Test email requested. Mode in effect: {mode}."})
    cfg = rules.email_settings()
    mode, reason = mail.mode_in_effect()
    return render(request, "core/email_settings.html", {
        "form": form, "message": message, "error": error, "cfg": cfg,
        "mode": mode, "reason": reason, "has_password": mail.has_password(), "key_set": mail.key_is_set(),
    })
