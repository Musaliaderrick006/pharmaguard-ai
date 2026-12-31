from datetime import timedelta

from .models import FacilityMedicineSetting
from .services import receive_stock
from django.test import TestCase

from . import tests


class Batch1Tests(TestCase):
    setUp = tests.InventoryServiceTestCase.setUp

    def test_pages_and_reorder_level(self):
        receive_stock(user=self.user, facility=self.facility, medicine=self.medicine,
                      batch_number="B1", expiry_date=self.today + timedelta(days=10),
                      quantity=5, cost_price=2, selling_price=3)
        self.client.force_login(self.user)
        for url in ["/inventory/", "/inventory/batches/", "/stock/movements/", "/stock/reorder-levels/"]:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.client.post("/stock/reorder-levels/", {"medicine": self.medicine.pk, "reorder_level": "8"})
        self.assertEqual(FacilityMedicineSetting.objects.get().reorder_level, 8)
        self.assertEqual(self.client.get("/medicines/abc/edit/").status_code, 404)

    def test_login_ignores_email_capitals(self):
        self.user.set_password("Test-only-pass-123")
        self.user.save()
        response = self.client.post("/accounts/login/", {"username": "Pharmacist@Example.com", "password": "Test-only-pass-123"})
        self.assertEqual(response.status_code, 302)
