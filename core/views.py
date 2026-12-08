from django.shortcuts import render


def permission_denied(request, exception=None):
    return render(request, "core/403.html", status=403)
