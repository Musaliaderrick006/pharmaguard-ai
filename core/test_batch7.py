from django.test import TestCase

from . import tests
from .models import AuditLog, FacilityMembership as FM


class Batch7Tests(TestCase):
    def setUp(self):
        tests.InventoryServiceTestCase.setUp(self)
        self.client.force_login(self.user)
        self.response = self.client.post("/organization/staff/", {
            "action": "add", "email": "New@Example.com", "name": "New", "role": "cashier"})
        self.member = FM.objects.get(user__email="new@example.com")

    def test_invite_link_and_limits(self):
        self.assertContains(self.response, "/set-password/")
        self.assertTrue(AuditLog.objects.exists())
        own = FM.objects.get(user=self.user)
        response = self.client.post("/organization/staff/", {"action": "toggle", "member": own.pk})
        self.assertEqual(response.status_code, 403)
        self.client.force_login(self.member.user)
        self.assertEqual(self.client.get("/organization/staff/").status_code, 403)
        self.assertEqual(self.client.get("/organization/audit/").status_code, 403)

    def test_facility_switch(self):
        self.client.post("/organization/facilities/", {
            "action": "add", "name": "Branch", "code": "BR", "facility_type": "retail_pharmacy"})
        branch = FM.objects.get(facility__code="BR").facility
        self.client.post("/organization/facilities/", {"action": "switch", "facility": branch.pk})
        self.assertEqual(self.client.get("/inventory/").context["facility"], branch)
        for url in ["/organization/facilities/", "/organization/audit/", "/organization/password/"]:
            self.assertEqual(self.client.get(url).status_code, 200, url)
