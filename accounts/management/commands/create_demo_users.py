"""Create the three demo accounts (administrator, operator, analyst).

No password is hardcoded. Supply one with --password, or the DEMO_USER_PASSWORD
environment variable; otherwise a random one is generated and printed ONCE.
"""
import os
import secrets

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from core.permissions import ADMIN, ANALYST, OPERATOR

DEMO = [
    ("admin", ADMIN, "Aditi", "Rao", True),
    ("operator", OPERATOR, "Omar", "Khan", False),
    ("analyst", ANALYST, "Anika", "Iyer", False),
]


class Command(BaseCommand):
    help = "Create demo users admin / operator / analyst (never use in production)."

    def add_arguments(self, parser):
        parser.add_argument("--password", help="Password for all demo users (default: $DEMO_USER_PASSWORD or random).")
        parser.add_argument("--reset", action="store_true", help="Reset the password of existing demo users.")

    def handle(self, *args, **opts):
        User = get_user_model()
        password = opts["password"] or os.environ.get("DEMO_USER_PASSWORD") or secrets.token_urlsafe(9)
        generated = not (opts["password"] or os.environ.get("DEMO_USER_PASSWORD"))
        created_any = False
        for username, role, first, last, is_super in DEMO:
            user, created = User.objects.get_or_create(username=username, defaults={
                "first_name": first, "last_name": last, "email": f"{username}@satguard.local",
                "is_staff": is_super, "is_superuser": is_super})
            if created or opts["reset"]:
                user.set_password(password)
                user.save()
                created_any = True
            profile = user.profile
            profile.role = role
            profile.organization = "SatGuard Demo Ground Segment"
            profile.save()
            self.stdout.write(f"  {'created' if created else 'exists '}: {username:9s} role={role}")
        if created_any:
            self.stdout.write(self.style.SUCCESS(f"Demo password: {password}" + ("  (randomly generated - note it now)" if generated else "")))
        else:
            self.stdout.write("Users already existed; passwords unchanged (use --reset --password X to change).")
