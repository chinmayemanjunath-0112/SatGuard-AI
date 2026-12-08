def client_ip(request):
    if request is None:
        return None
    fwd = request.META.get("HTTP_X_FORWARDED_FOR")
    return (fwd.split(",")[0].strip() if fwd else request.META.get("REMOTE_ADDR")) or None


def log_activity(user, action, detail="", request=None):
    """Write a row to the user activity log (SQLite)."""
    from accounts.models import UserActivityLog

    UserActivityLog.objects.create(
        user=user if getattr(user, "is_authenticated", False) else None,
        action=action,
        detail=str(detail)[:500],
        ip_address=client_ip(request),
    )
