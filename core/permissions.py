"""Role based access control.

Roles (stored on ``accounts.UserProfile.role``) map to *capabilities*. Views are
protected with ``@capability_required("...")``; templates use ``caps`` from the
context processor to hide controls the user may not use. Hiding is only a UX
nicety - every endpoint re-checks on the server.
"""
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import JsonResponse

ADMIN, OPERATOR, ANALYST = "ADMIN", "OPERATOR", "ANALYST"

CAPABILITIES = {
    "view_telemetry": {ADMIN, OPERATOR, ANALYST},
    "view_ai": {ADMIN, OPERATOR, ANALYST},
    "view_alerts": {ADMIN, OPERATOR, ANALYST},
    "view_missions": {ADMIN, OPERATOR, ANALYST},
    "generate_reports": {ADMIN, ANALYST},
    "execute_commands": {ADMIN, OPERATOR},
    "ack_alerts": {ADMIN, OPERATOR},
    "control_simulation": {ADMIN, OPERATOR},
    "manage_missions": {ADMIN},
    "manage_satellites": {ADMIN},
    "manage_stations": {ADMIN},
    "manage_users": {ADMIN},
    "retrain_model": {ADMIN, ANALYST},
}


def role_of(user):
    if not user.is_authenticated:
        return None
    if user.is_superuser:
        return ADMIN
    profile = getattr(user, "profile", None)
    return profile.role if profile else ANALYST


def has_capability(user, cap):
    role = role_of(user)
    return role is not None and role in CAPABILITIES.get(cap, set())


def capabilities_for(user):
    return {cap: has_capability(user, cap) for cap in CAPABILITIES}


def _wants_json(request):
    return "/api/" in request.path or request.headers.get("Accept", "").startswith("application/json")


def capability_required(cap):
    """Login + capability check. API paths get JSON 401/403, pages get redirect/403 page."""

    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                if _wants_json(request):
                    return JsonResponse({"ok": False, "error": "Authentication required."}, status=401)
                return login_required(view)(request, *args, **kwargs)
            if not has_capability(request.user, cap):
                from core.activity import log_activity

                log_activity(request.user, "ACCESS_DENIED", f"{request.path} needs '{cap}'", request)
                if _wants_json(request):
                    return JsonResponse({"ok": False, "error": f"Your role does not permit '{cap}'."}, status=403)
                raise PermissionDenied
            return view(request, *args, **kwargs)

        return wrapper

    return decorator
