from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

from .permissions import has_capability


def capability_required(capability):
    """Login first, then the capability check. Views never check role names directly."""
    def decorator(view):
        @wraps(view)
        @login_required(login_url="staff:login")
        def wrapper(request, *args, **kwargs):
            if not has_capability(request.user, capability):
                raise PermissionDenied
            return view(request, *args, **kwargs)
        return wrapper
    return decorator
