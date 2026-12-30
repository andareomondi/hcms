"""Applies the licence state to every request. See docs/licence.md."""
from django.shortcuts import render

from . import keys

# Always open, so people can sign in, sign out, and reach the licence page to fix a lock.
PUBLIC_PREFIXES = ("/static/", "/staff/login/", "/staff/logout/", "/access/", "/licence/")
READ_METHODS = ("GET", "HEAD", "OPTIONS")


def _is_export(request):
    return "pdf" in request.path.lower() or "/print" in request.path or request.GET.get("download") == "1"


class LicenceMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not keys.configured_public_key() or request.path.startswith(PUBLIC_PREFIXES):
            return self.get_response(request)
        status = keys.current_status()
        if status.state == keys.LOCKED:
            return render(request, "licence/locked.html", {"status": status}, status=423)
        if status.state == keys.READ_ONLY:
            if request.method not in READ_METHODS:
                return render(request, "licence/readonly.html",
                              {"status": status, "reason": "Changes cannot be saved"}, status=403)
            if _is_export(request):
                return render(request, "licence/readonly.html",
                              {"status": status, "reason": "Printing and export are off"}, status=403)
        return self.get_response(request)
