from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST
from django.contrib.auth.decorators import login_required

from .services import mark_all_read, mark_read, unread_for


def _safe_next(request, default="/"):
    target = request.POST.get("next") or default
    if url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}):
        return target
    return default


@login_required(login_url="staff:login")
def dropdown_view(request):
    items = unread_for(request.user).order_by("-created_at")[:8]
    return render(request, "notifications/_dropdown.html", {"recent_notifications": items})


@login_required(login_url="staff:login")
def count_view(request):
    return render(request, "notifications/_badge.html", {"count": unread_for(request.user).count()})


@login_required(login_url="staff:login")
@require_POST
def mark_read_view(request, notification_id):
    mark_read(request.user, notification_id)
    return redirect(_safe_next(request))


@login_required(login_url="staff:login")
@require_POST
def mark_all_read_view(request):
    mark_all_read(request.user)
    return redirect(_safe_next(request))
