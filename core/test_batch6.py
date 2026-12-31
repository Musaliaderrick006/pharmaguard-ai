from datetime import timedelta

from django.test import TestCase

from . import tests
from .models import Expense, FacilityMembership
from .services import receive_stock
from .stock_control import count_stock


class Batch6Tests(TestCase):
    def test_profit_and_loss(self):
        tests.InventoryServiceTestCase.setUp(self)
        batch = receive_stock(
            user=self.user, facility=self.facility, medicine=self.medicine,
            batch_number="B6", expiry_date=self.today + timedelta(days=200),
            quantity=10, cost_price=2, selling_price=5)
        FacilityMembership.objects.update(role=FacilityMembership.Role.MANAGER)
        self.client.force_login(self.user)
        self.client.post("/sales/new/", {
            "token": "11111111-1111-1111-1111-111111111111", "medicine": self.medicine.pk,
            "quantity": "4", "payment_method": "cash", "amount_paid": "20",
            "expected_total": "20.00", "confirm": ""})
        count_stock(user=self.user, facility=self.facility,
                    counts=[(batch.pk, "6", "5")], reason="Broken")
        self.client.post("/finance/expenses/", {
            "date": self.today, "category": "rent", "description": "Rent", "amount": "3"})
        report = dict(self.client.get("/finance/reports/").context["summary"])
        self.assertEqual(report["Sales revenue"], 20)
        self.assertEqual(report["Cost of goods sold"], 8)
        self.assertEqual(report["Net profit"], 7)  # 20 - 8 - 2 loss - 3 rent
        self.client.post(f"/finance/expenses/{Expense.objects.get().pk}/void/")
        report = dict(self.client.get("/finance/reports/").context["summary"])
        self.assertEqual(report["Net profit"], 10)
        self.assertContains(self.client.get("/finance/reports/?export=csv"), "Net profit,10.00")
