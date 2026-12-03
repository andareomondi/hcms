from django.views.decorators.http import require_POST
from core.pagination import keep_query, paginate
from django.contrib.auth.decorators import login_required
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
    if request.GET.get("format") == "csv":
        return _audit_csv(request, logs_qs)
    page_obj = paginate(request, logs_qs)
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


def _audit_csv(request, queryset):
    """CSV export of the filtered audit rows. IP addresses are deliberately left out of exports."""
    import csv
    from django.http import HttpResponse
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="audit-{timezone.localdate()}.csv"'
    writer = csv.writer(response)
    writer.writerow(["timestamp (Africa/Nairobi)", "actor", "employee_id", "role", "action",
                     "description", "target_type", "target_id", "checksum"])
    for row in queryset.iterator():
        writer.writerow([timezone.localtime(row.created_at).strftime("%Y-%m-%d %H:%M:%S"), row.actor_name,
                         row.actor_employee_id, row.actor_role, row.action, row.description,
                         row.target_type, row.target_id, row.checksum])
    # Exporting is itself a sensitive read, so it is audited.
    from .audit import log_action
    log_action(request.user, "AUDIT_EXPORTED", detail={"rows": queryset.count()})
    return response


@capability_required(Cap.AUDIT_VIEW)
@require_POST
def reveal_ip(request, pk):
    """Shows the IP of one audit row. Every reveal is itself audited."""
    from django.http import HttpResponse
    from .audit import log_action
    from .ip_crypto import decrypt_ip
    row = AuditEvent.objects.filter(pk=pk).first()
    if row is None or not row.has_ip:
        return HttpResponse("")
    ip = decrypt_ip(row.detail.get("ip", ""))
    log_action(request.user, "AUDIT_IP_REVEALED", target=row,
               detail={"description": f"IP of audit row {row.action} was revealed."})
    return HttpResponse(f'<span class="font-mono text-xs">{ip or "unavailable (key not set)"}</span>')
