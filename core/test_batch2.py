from datetime import timedelta

from django.core.exceptions import ValidationError
from django.test import TestCase

from . import tests
from .models import StockMovement
from .services import dispense_stock, receive_stock
from .stock_control import batch_action, count_stock


class Batch2Tests(TestCase):
    def setUp(self):
        tests.InventoryServiceTestCase.setUp(self)
        self.batch = receive_stock(
            user=self.user, facility=self.facility, medicine=self.medicine,
            batch_number="B2", expiry_date=self.today + timedelta(days=20),
            quantity=10, cost_price=2, selling_price=3)
        self.who = {"user": self.user, "facility": self.facility}

    def test_count_adjusts_and_records(self):
        count_stock(**self.who, counts=[(self.batch.pk, "10", "7")], reason="Count")
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.quantity_remaining, 7)
        self.assertEqual(StockMovement.objects.filter(movement_type="adjustment_out").get().quantity, 3)
        with self.assertRaises(ValidationError):
            count_stock(**self.who, counts=[(self.batch.pk, "10", "9")], reason="Stale")

    def test_quarantine_blocks_dispensing_then_write_off(self):
        batch_action(**self.who, batch_id=self.batch.pk, action="quarantine", reason="Check")
        with self.assertRaises(ValidationError):
            dispense_stock(**self.who, medicine=self.medicine, quantity=1)
        batch_action(**self.who, batch_id=self.batch.pk, action="dispose", reason="Damaged")
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.quantity_remaining, 0)

    def test_pages_load(self):
        self.client.force_login(self.user)
        for url in ["/stock/count/", "/stock/expiry/", "/stock/expiry/?view=expired"]:
            self.assertEqual(self.client.get(url).status_code, 200, url)
