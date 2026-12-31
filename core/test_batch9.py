import uuid
from datetime import timedelta

from django.test import TestCase

from . import tests
from .models import FacilityMembership as FM, Sale, StockBatch
from .services import receive_stock


class Batch9Tests(TestCase):
    def setUp(self):
        tests.InventoryServiceTestCase.setUp(self)
        self.medicine.barcode = "12345"
        self.medicine.save()
        receive_stock(user=self.user, facility=self.facility, medicine=self.medicine,
                      batch_number="B9", expiry_date=self.today + timedelta(days=200),
                      quantity=10, cost_price=2, selling_price=5)
        FM.objects.update(role=FM.Role.MANAGER)
        self.client.force_login(self.user)
        self.data = {"token": str(uuid.uuid4()), "medicine": str(self.medicine.pk), "quantity": "4",
                     "discount": "10", "payment_method": "cash", "amount_paid": "18",
                     "expected_total": "18.00", "confirm": ""}

    def stock(self):
        return StockBatch.objects.get().quantity_remaining

    def test_discount_returns_and_report(self):
        self.client.post("/sales/new/", self.data)
        sale = Sale.objects.get()
        self.assertEqual((sale.total, sale.discount), (18, 2))
        item = sale.items.get()
        url = f"/sales/{sale.pk}/return/"
        back = {"token": str(uuid.uuid4()), f"qty_{item.pk}": "1", "restock": "on", "reason": "Unused"}
        self.client.post(url, back)
        self.client.post(url, back)
        self.assertEqual(self.stock(), 7)
        self.client.post("/stock/supplier-returns/", {
            "token": str(uuid.uuid4()), "batch": StockBatch.objects.get().pk,
            "quantity": "2", "credit": "4", "reason": "Damaged"})
        self.assertEqual(self.stock(), 5)
        summary = dict(self.client.get("/finance/reports/").context["summary"])
        self.assertEqual(summary["Sales revenue"], 13.5)
        self.assertEqual(summary["Cost of goods sold"], 6)
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_cashier_sells_with_barcode_but_cannot_discount(self):
        FM.objects.update(role=FM.Role.CASHIER)
        response = self.client.post("/sales/new/", {"token": str(uuid.uuid4()), "scan": "12345", "review": ""})
        self.assertEqual(response.context["total"], 5)
        self.client.post("/sales/new/", self.data)
        self.assertEqual(Sale.objects.count(), 0)
        self.client.post("/sales/new/", {**self.data, "discount": "", "amount_paid": "20", "expected_total": "20.00"})
        self.assertEqual(Sale.objects.count(), 1)
