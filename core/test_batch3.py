import uuid
from datetime import timedelta

from django.test import TestCase

from . import tests
from .models import Sale
from .services import receive_stock


class Batch3Tests(TestCase):
    def setUp(self):
        tests.InventoryServiceTestCase.setUp(self)
        self.batch = receive_stock(
            user=self.user, facility=self.facility, medicine=self.medicine,
            batch_number="B3", expiry_date=self.today + timedelta(days=200),
            quantity=10, cost_price=2, selling_price=5)
        self.client.force_login(self.user)
        self.data = {"token": str(uuid.uuid4()), "medicine": str(self.medicine.pk),
                     "quantity": "3", "payment_method": "cash", "amount_paid": "20",
                     "expected_total": "15.00", "confirm": ""}

    def test_sale_updates_stock_once(self):
        first = self.client.post("/sales/new/", self.data)
        self.client.post("/sales/new/", self.data)
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.quantity_remaining, 7)
        self.assertEqual(Sale.objects.get().change, 5)
        self.assertEqual(self.client.get(first.url).status_code, 200)
        self.assertEqual(self.client.get("/sales/").status_code, 200)

    def test_short_cash_changes_nothing(self):
        response = self.client.post("/sales/new/", {**self.data, "amount_paid": "1"})
        self.assertContains(response, "less than the total")
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.quantity_remaining, 10)
        self.assertEqual(Sale.objects.count(), 0)

    def test_prescription_needs_reference(self):
        self.medicine.requires_prescription = True
        self.medicine.save()
        self.assertContains(self.client.post("/sales/new/", self.data), "prescription reference")
        self.assertEqual(Sale.objects.count(), 0)
