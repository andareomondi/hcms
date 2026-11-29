from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import redirect, render
from django.utils import timezone

from rules import Cap
from staff.decorators import capability_required
from staff.services import post_login_destination

from .models import AuditEvent


def home(request):
    if not request.user.is_authenticated:
        return redirect("staff:login")
    return redirect(post_login_destination(request.user))


def _filtered_events(query, action_filter):
    qs = AuditEvent.objects.all()
    if action_filter:
        qs = qs.filter(action=action_filter)
    if query:
        qs = qs.filter(Q(actor_name__icontains=query) | Q(actor_employee_id__icontains=query)
                       | Q(action__icontains=query) | Q(target_id__icontains=query)
                       | Q(target_type__icontains=query))
    return qs


@capability_required(Cap.AUDIT_VIEW)
def audit_log(request):
    """Same behaviour as the original audit page: search, action filter, 30 rows a page, live feed via htmx."""
    query = request.GET.get("q", "").strip()
    action_filter = request.GET.get("action", "").strip()
    logs_qs = _filtered_events(query, action_filter)
    page_obj = Paginator(logs_qs, 30).get_page(request.GET.get("page"))
    context = {
        "page_obj": page_obj,
        "logs": page_obj.object_list,
        "query": query,
        "action_filter": action_filter,
        "total_logs": AuditEvent.objects.count(),
        "today_logs": AuditEvent.objects.filter(created_at__date=timezone.localdate()).count(),
        "unique_actors_count": AuditEvent.objects.exclude(actor_user_id=None)
                                                  .values("actor_user_id").distinct().count(),
        "action_types": AuditEvent.objects.values_list("action", flat=True).distinct().order_by("action"),
    }
    if request.headers.get("HX-Request"):
        return render(request, "core/_audit_feed.html", context)
    return render(request, "core/audit_log.html", context)
