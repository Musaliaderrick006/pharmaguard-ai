from datetime import timedelta

from django.core.cache import cache
from django.test import TestCase

from . import tests
from .models import AdjustmentRequest, FacilityMembership as FM, StockBatch
from .safety import decide, submit_counts
from .services import receive_stock


class Batch10Tests(TestCase):
    def setUp(self):
        cache.clear()
        tests.InventoryServiceTestCase.setUp(self)
        self.batch = receive_stock(
            user=self.user, facility=self.facility, medicine=self.medicine,
            batch_number="B10", expiry_date=self.today + timedelta(days=200),
            quantity=10, cost_price=2, selling_price=5)

    def test_second_person_approves(self):
        other = type(self.user).objects.create_user(email="two@example.com", password="x-Long-pass-9")
        self.organization.memberships.create(user=other)
        FM.objects.create(user=other, facility=self.facility, role=FM.Role.PHARMACIST)
        submit_counts(user=self.user, facility=self.facility,
                      counts=[(self.batch.pk, "10", "8")], reason="Count")
        item = AdjustmentRequest.objects.get()
        self.assertEqual(StockBatch.objects.get().quantity_remaining, 10)
        with self.assertRaises(Exception):
            decide(user=self.user, facility=self.facility, pk=item.pk, approve=True)
        decide(user=other, facility=self.facility, pk=item.pk, approve=True)
        self.assertEqual(StockBatch.objects.get().quantity_remaining, 8)

    def test_login_blocks_after_five_failures(self):
        data = {"username": "pharmacist@example.com", "password": "wrong"}
        codes = [self.client.post("/accounts/login/", data).status_code for _ in range(6)]
        self.assertEqual(codes[-1], 429)

    def test_pages_load(self):
        self.client.force_login(self.user)
        for url in ["/stock/approvals/", "/stock/requests/", "/stock/controlled-register/"]:
            self.assertEqual(self.client.get(url).status_code, 200, url)
