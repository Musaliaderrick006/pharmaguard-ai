from datetime import timedelta
from io import StringIO

from django.core import mail
from django.core.management import call_command
from django.test import TestCase

from . import tests
from .models import FacilityMembership as FM
from .services import receive_stock


class Batch11Tests(TestCase):
    def setUp(self):
        tests.InventoryServiceTestCase.setUp(self)
        receive_stock(user=self.user, facility=self.facility, medicine=self.medicine,
                      batch_number="B11", expiry_date=self.today + timedelta(days=10),
                      quantity=10, cost_price=2, selling_price=5)
        FM.objects.update(role=FM.Role.MANAGER)
        self.client.force_login(self.user)

    def test_dashboard_exports_and_email(self):
        self.assertContains(self.client.get("/my-dashboard/"), "Net profit")
        self.assertTrue(self.client.get("/finance/reports/?export=xlsx").content.startswith(b"PK"))
        self.assertTrue(self.client.get("/finance/reports/?export=pdf").content.startswith(b"%PDF"))
        call_command("send_alerts", stdout=StringIO())
        self.assertIn("expiring", mail.outbox[0].body)

    def test_cashier_sees_no_profit(self):
        FM.objects.update(role=FM.Role.CASHIER)
        self.assertNotContains(self.client.get("/my-dashboard/"), "Net profit")
