import uuid
from datetime import timedelta

from django.test import TestCase

from . import tests
from .models import FacilityMembership, Patient, Prescription, StockBatch
from .services import receive_stock


class Batch5Tests(TestCase):
    def setUp(self):
        tests.InventoryServiceTestCase.setUp(self)
        receive_stock(user=self.user, facility=self.facility, medicine=self.medicine,
                      batch_number="B5", expiry_date=self.today + timedelta(days=200),
                      quantity=20, cost_price=2, selling_price=5)
        self.patient = Patient.objects.create(
            facility=self.facility, full_name="Test Patient", allergies="None known")
        self.client.force_login(self.user)
        self.client.post(f"/patients/{self.patient.pk}/", {
            "prescriber_name": "Dr Test", "written_on": self.today, "valid_until": self.today,
            "medicine": self.medicine.pk, "directions": "As directed", "quantity": "10"})
        self.rx = Prescription.objects.get()
        self.url = f"/prescriptions/{self.rx.pk}/"
        item = self.rx.items.get()
        self.data = {"action": "dispense", "confirm": "", "token": str(uuid.uuid4()),
                     f"qty_{item.pk}": "4", "expected_total": "20.00",
                     "payment_method": "cash", "amount_paid": "20"}

    def stock(self):
        return StockBatch.objects.get().quantity_remaining

    def test_approve_then_part_dispense_once(self):
        self.client.post(self.url, self.data)
        self.assertEqual(self.stock(), 20)  # not approved yet
        self.client.post(self.url, {"action": "approve"})
        self.client.post(self.url, self.data)
        self.client.post(self.url, self.data)
        self.assertEqual(self.stock(), 16)
        self.assertEqual(self.rx.items.get().outstanding, 6)
        self.assertContains(self.client.get(self.url), "Approved")

    def test_allergy_blocks_approval(self):
        Patient.objects.update(allergies="paracetamol")
        self.assertContains(self.client.post(self.url, {"action": "approve"}), "allergy")

    def test_cashier_cannot_see_patients(self):
        FacilityMembership.objects.update(role=FacilityMembership.Role.CASHIER)
        self.assertEqual(self.client.get(f"/patients/{self.patient.pk}/").status_code, 403)
