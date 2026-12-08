"""Write login / logout / failed-login events to the user activity log."""
from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.dispatch import receiver

from core.activity import log_activity


@receiver(user_logged_in)
def on_login(sender, request, user, **kwargs):
    log_activity(user, "LOGIN", "Signed in", request)


@receiver(user_logged_out)
def on_logout(sender, request, user, **kwargs):
    if user:
        log_activity(user, "LOGOUT", "Signed out", request)


@receiver(user_login_failed)
def on_failed(sender, credentials, request=None, **kwargs):
    log_activity(None, "LOGIN_FAILED", f"Failed login for '{credentials.get('username', '')}'", request)
