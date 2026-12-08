"""Shared test helpers: fresh in-memory MongoDB per test + one user per role + a sample satellite."""
from django.contrib.auth import get_user_model
import logging

from django.test import TestCase

from core import mongo

PASSWORD = "Test-Pass-98765"


class SatGuardTestCase(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        logging.getLogger("django.request").setLevel(logging.CRITICAL)      # expected 401/403/503 responses are not errors in tests
        logging.getLogger("django.security").setLevel(logging.CRITICAL)

    @classmethod
    def setUpTestData(cls):
        U = get_user_model()
        cls.admin = U.objects.create_user("t_admin", "a@example.com", PASSWORD, is_superuser=True, is_staff=True)
        cls.operator = U.objects.create_user("t_operator", "o@example.com", PASSWORD)
        cls.analyst = U.objects.create_user("t_analyst", "n@example.com", PASSWORD)
        cls.operator.profile.role = "OPERATOR"; cls.operator.profile.save()
        cls.analyst.profile.role = "ANALYST"; cls.analyst.profile.save()
        from satellites.models import Satellite
        cls.sat = Satellite.objects.create(satellite_id="TST-SAT-01", name="Test Sat", altitude_km=550, inclination_deg=97.6)

    def setUp(self):
        mongo.reset_connection()          # mongomock => brand-new empty database for every test
        mongo.get_db()
        self.addCleanup(mongo.reset_connection)

    def login(self, user):
        self.client.logout()
        self.assertTrue(self.client.login(username=user.username, password=PASSWORD))
