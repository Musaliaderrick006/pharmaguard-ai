from datetime import timedelta

from django.test import TestCase

from . import tests
from .models import FacilityMembership, PurchaseOrder, StockBatch, Supplier


class Batch4Tests(TestCase):
    def test_order_to_payment(self):
        tests.InventoryServiceTestCase.setUp(self)
        FacilityMembership.objects.update(role=FacilityMembership.Role.MANAGER)
        supplier = Supplier.objects.create(organization=self.organization, name="S")
        self.client.force_login(self.user)
        data = {"supplier": str(supplier.pk), "form-TOTAL_FORMS": "1", "form-INITIAL_FORMS": "0",
                "form-0-medicine": str(self.medicine.pk), "form-0-quantity": "10", "form-0-unit_price": "4"}
        url = self.client.post("/purchasing/", data).url
        order = PurchaseOrder.objects.get()
        delivery = {"action": "receive", "item": order.items.get().pk, "batch_number": "P1",
                    "expiry_date": self.today + timedelta(days=300), "quantity": "10", "selling_price": "6"}
        self.client.post(url, delivery)
        self.assertEqual(StockBatch.objects.count(), 0)  # not approved yet
        self.client.post(url, {"action": "approve"})
        self.client.post(url, delivery)
        self.client.post(url, delivery)  # repeat must not add stock
        self.assertEqual(StockBatch.objects.get().quantity_remaining, 10)
        self.client.post(url, {"action": "invoice", "number": "INV1", "amount": "40"})
        invoice = order.invoices.get()
        self.client.post(url, {"action": "pay", "invoice": invoice.pk, "amount": "50", "reference": "x"})
        self.client.post(url, {"action": "pay", "invoice": invoice.pk, "amount": "15", "reference": "y"})
        invoice.refresh_from_db()
        self.assertEqual(invoice.balance, 25)
        self.assertContains(self.client.get(url), "INV1")
        self.assertEqual(self.client.get("/purchasing/").status_code, 200)
