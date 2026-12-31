from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from . import tests
from .models import FacilityMembership as FM, Medicine


class Batch12Tests(TestCase):
    def setUp(self):
        tests.InventoryServiceTestCase.setUp(self)
        FM.objects.update(role=FM.Role.MANAGER)
        self.client.force_login(self.user)

    def upload(self, rows):
        head = "generic_name,dosage_form,requires_prescription,is_controlled\n"
        return self.client.post("/medicines/catalogue/", {
            "file": SimpleUploadedFile("m.csv", (head + rows).encode())}, follow=True)

    def test_import_is_all_or_nothing(self):
        before = Medicine.objects.count()
        self.assertContains(self.upload("Ibuprofen,tablet,no,no\nBad,tablet,maybe,no\n"), "Nothing imported")
        self.assertEqual(Medicine.objects.count(), before)
        self.upload("Ibuprofen,tablet,no,no\n")
        self.upload("Ibuprofen,tablet,no,no\n")
        self.assertEqual(Medicine.objects.count(), before + 1)
        self.assertContains(self.client.get("/medicines/catalogue/?export=medicines"), "Ibuprofen")
