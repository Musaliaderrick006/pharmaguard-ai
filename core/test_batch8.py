from datetime import timedelta

from django.test import TestCase

from . import tests
from .models import Facility, FacilityMembership as FM, StockBatch, StockTransfer
from .services import receive_stock
from .transfers import receive, send


class Batch8Tests(TestCase):
    def test_transfer_and_pages(self):
        tests.InventoryServiceTestCase.setUp(self)
        batch = receive_stock(
            user=self.user, facility=self.facility, medicine=self.medicine,
            batch_number="B8", expiry_date=self.today + timedelta(days=20),
            quantity=10, cost_price=2, selling_price=5)
        branch = Facility.objects.create(organization=self.organization, name="Branch",
                                         code="BR8", facility_type=self.facility.facility_type)
        FM.objects.create(user=self.user, facility=branch, role=FM.Role.PHARMACIST)
        transfer = send(user=self.user, source=self.facility, destination=branch,
                        batch_id=batch.pk, quantity="4")
        receive(user=self.user, facility=branch, transfer_id=transfer.pk, quantity="3", note="One broken")
        batch.refresh_from_db()
        self.assertEqual(batch.quantity_remaining, 6)
        self.assertEqual(StockBatch.objects.get(facility=branch).quantity_remaining, 3)
        self.client.force_login(self.user)
        for url in ["/stock/transfers/", "/notifications/", "/manifest.webmanifest", "/sw.js"]:
            self.assertEqual(self.client.get(url).status_code, 200, url)
