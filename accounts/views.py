from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render

from core.activity import log_activity
from core.permissions import capability_required

from .forms import ProfileForm, RegisterForm, UserAdminForm
from .models import UserActivityLog

User = get_user_model()


def register(request):
    if request.user.is_authenticated:
        return redirect("dashboard:home")
    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        log_activity(user, "REGISTER", "Self registration (role ANALYST)", request)
        login(request, user)
        messages.success(request, "Welcome to SatGuard AI. Your account was created with the Analyst role.")
        return redirect("dashboard:home")
    return render(request, "accounts/register.html", {"form": form})


@login_required
def profile(request):
    recent = UserActivityLog.objects.filter(user=request.user)[:10]
    return render(request, "accounts/profile.html", {"recent": recent})


@login_required
def profile_edit(request):
    form = ProfileForm(request.POST or None, instance=request.user.profile, user=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        log_activity(request.user, "PROFILE_UPDATE", "Profile edited", request)
        messages.success(request, "Profile updated.")
        return redirect("profile")
    return render(request, "accounts/profile_edit.html", {"form": form})


@capability_required("manage_users")
def user_list(request):
    q = request.GET.get("q", "").strip()
    users = User.objects.select_related("profile").order_by("username")
    if q:
        users = users.filter(Q(username__icontains=q) | Q(email__icontains=q) | Q(first_name__icontains=q) | Q(last_name__icontains=q))
    return render(request, "accounts/user_list.html", {"users": users, "q": q})


@capability_required("manage_users")
def user_create(request):
    form = UserAdminForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        log_activity(request.user, "USER_CREATE", f"Created {user.username} ({user.profile.role})", request)
        messages.success(request, f"User {user.username} created.")
        return redirect("user_list")
    return render(request, "accounts/user_form.html", {"form": form, "title": "Add user"})


@capability_required("manage_users")
def user_update(request, pk):
    target = get_object_or_404(User, pk=pk)
    form = UserAdminForm(request.POST or None, instance=target)
    if request.method == "POST" and form.is_valid():
        if target == request.user and (not form.cleaned_data["is_active"] or form.cleaned_data["role"] != "ADMIN") and not target.is_superuser:
            messages.error(request, "You cannot deactivate or demote your own account.")
        else:
            form.save()
            log_activity(request.user, "USER_UPDATE", f"Updated {target.username} (role {target.profile.role})", request)
            messages.success(request, f"User {target.username} updated.")
            return redirect("user_list")
    return render(request, "accounts/user_form.html", {"form": form, "title": f"Edit {target.username}", "target": target})


@capability_required("manage_users")
def user_delete(request, pk):
    target = get_object_or_404(User, pk=pk)
    if target == request.user:
        messages.error(request, "You cannot delete your own account.")
        return redirect("user_list")
    if request.method == "POST":
        name = target.username
        target.delete()
        log_activity(request.user, "USER_DELETE", f"Deleted {name}", request)
        messages.success(request, f"User {name} deleted.")
        return redirect("user_list")
    return render(request, "accounts/user_confirm_delete.html", {"target": target})


@capability_required("manage_users")
def activity_log(request):
    qs = UserActivityLog.objects.select_related("user")
    action, uid = request.GET.get("action", ""), request.GET.get("user", "")
    if action:
        qs = qs.filter(action=action)
    if uid.isdigit():
        qs = qs.filter(user_id=uid)
    page = Paginator(qs, 40).get_page(request.GET.get("page"))
    actions = UserActivityLog.objects.values_list("action", flat=True).distinct().order_by("action")
    return render(request, "accounts/activity_log.html", {"page": page, "actions": actions, "users": User.objects.order_by("username"),
                                                        "f_action": action, "f_user": uid})
