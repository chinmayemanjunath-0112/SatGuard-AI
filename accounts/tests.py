from django.contrib.auth import get_user_model
from django.urls import reverse

from core.testing import PASSWORD, SatGuardTestCase


class AuthTests(SatGuardTestCase):
    def test_login_required_redirects(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 302); self.assertIn("login", r["Location"])

    def test_login_and_logout(self):
        r = self.client.post(reverse("login"), {"username": "t_admin", "password": PASSWORD})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.client.get("/").status_code, 200)
        self.client.post(reverse("logout")); self.assertEqual(self.client.get("/").status_code, 302)

    def test_wrong_password_rejected(self):
        r = self.client.post(reverse("login"), {"username": "t_admin", "password": "nope"})
        self.assertEqual(r.status_code, 200); self.assertNotIn("_auth_user_id", self.client.session)

    def test_registration_creates_analyst_and_validates_password(self):
        r = self.client.post(reverse("register"), {"username": "newbie", "first_name": "N", "email": "x@example.com", "password1": "123", "password2": "123"})
        self.assertEqual(r.status_code, 200); self.assertFalse(get_user_model().objects.filter(username="newbie").exists())
        self.client.post(reverse("register"), {"username": "newbie", "first_name": "N", "email": "x@example.com", "password1": "Strong-Pass-5566!", "password2": "Strong-Pass-5566!"})
        u = get_user_model().objects.get(username="newbie"); self.assertEqual(u.profile.role, "ANALYST")   # never self-assigned admin

    def test_registration_cannot_pick_role(self):
        self.client.post(reverse("register"), {"username": "sneaky", "first_name": "S", "email": "s@example.com", "password1": "Strong-Pass-5566!", "password2": "Strong-Pass-5566!", "role": "ADMIN"})
        self.assertEqual(get_user_model().objects.get(username="sneaky").profile.role, "ANALYST")

    def test_password_reset_page_and_email(self):
        from django.core import mail
        self.assertEqual(self.client.get(reverse("password_reset")).status_code, 200)
        self.client.post(reverse("password_reset"), {"email": "a@example.com"}); self.assertEqual(len(mail.outbox), 1)

    def test_profile_edit_persists(self):
        self.login(self.operator)
        self.client.post(reverse("profile_edit"), {"first_name": "Ada", "last_name": "L", "email": "o@example.com", "phone": "", "organization": "ECE", "bio": ""})
        self.operator.refresh_from_db(); self.assertEqual(self.operator.first_name, "Ada")

    def test_login_is_logged(self):
        from accounts.models import UserActivityLog
        self.client.post(reverse("login"), {"username": "t_admin", "password": PASSWORD})
        self.assertTrue(UserActivityLog.objects.filter(user=self.admin, action__icontains="LOGIN").exists())


class UserManagementTests(SatGuardTestCase):
    def test_only_admin_can_list_users(self):
        for u, code in ((self.admin, 200), (self.operator, 403), (self.analyst, 403)):
            self.login(u); self.assertEqual(self.client.get(reverse("user_list")).status_code, code)

    def test_admin_user_crud(self):
        self.login(self.admin)
        r = self.client.post(reverse("user_create"), {"username": "crud1", "email": "c@example.com", "first_name": "C", "last_name": "R", "role": "OPERATOR",
                                                    "password": "Strong-Pass-5566!", "is_active": "on"})
        self.assertEqual(r.status_code, 302, getattr(r, "context", None) and r.context["form"].errors)
        u = get_user_model().objects.get(username="crud1"); self.assertEqual(u.profile.role, "OPERATOR")
        self.client.post(reverse("user_delete", args=[u.pk])); self.assertFalse(get_user_model().objects.filter(pk=u.pk).exists())
