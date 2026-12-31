
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.utils import timezone

from .models import (
    Facility,
    FacilityMembership,
    Medicine,
    Organization,
    OrganizationMembership,
    StockBatch,
    StockMovement,
)
from .services import receive_stock, dispense_stock


User = get_user_model()


class InventoryServiceTestCase(TestCase):
    """Tests for stock receiving, dispensing and access control."""

    def setUp(self):
        self.user = User.objects.create_user(
            email="pharmacist@example.com",
            password="TestPassword123!",
        )

        self.organization = Organization.objects.create(
            name="Test Pharmacy",
            created_by=self.user,
        )

        OrganizationMembership.objects.create(
            organization=self.organization,
            user=self.user,
            role=OrganizationMembership.Role.OWNER,
            status=OrganizationMembership.Status.ACTIVE,
        )

        self.facility = Facility.objects.create(
            organization=self.organization,
            name="Main Pharmacy",
            code="MAIN",
        )

        FacilityMembership.objects.create(
            facility=self.facility,
            user=self.user,
            role=FacilityMembership.Role.PHARMACIST,
            status=FacilityMembership.Status.ACTIVE,
        )

        self.medicine = Medicine.objects.create(
            organization=self.organization,
            generic_name="Paracetamol",
            strength="500mg",
            dosage_form=Medicine.DosageForm.TABLET,
        )

        self.today = timezone.localdate()

    # -----------------------------------------------------
    # RECEIVING TESTS
    # -----------------------------------------------------

    def test_receive_stock_creates_batch_and_movement(self):
        batch = receive_stock(
            user=self.user,
            facility=self.facility,
            medicine=self.medicine,
            batch_number="PARA-001",
            expiry_date=self.today + timedelta(days=365),
            quantity=Decimal("100"),
            cost_price=Decimal("2.50"),
            selling_price=Decimal("5.00"),
        )

        self.assertEqual(batch.quantity_received, Decimal("100"))
        self.assertEqual(batch.quantity_remaining, Decimal("100"))
        self.assertEqual(batch.status, StockBatch.Status.ACTIVE)

        self.assertEqual(
            StockMovement.objects.filter(
                batch=batch,
                movement_type=StockMovement.MovementType.RECEIPT,
            ).count(),
            1,
        )

    def test_receive_stock_rejects_expired_batch(self):
        with self.assertRaises(ValidationError):
            receive_stock(
                user=self.user,
                facility=self.facility,
                medicine=self.medicine,
                batch_number="EXPIRED-001",
                expiry_date=self.today - timedelta(days=1),
                quantity=10,
                cost_price=2,
                selling_price=5,
            )

        self.assertEqual(StockBatch.objects.count(), 0)
        self.assertEqual(StockMovement.objects.count(), 0)

    def test_receive_stock_rejects_negative_quantity(self):
        with self.assertRaises(ValidationError):
            receive_stock(
                user=self.user,
                facility=self.facility,
                medicine=self.medicine,
                batch_number="NEGATIVE-001",
                expiry_date=self.today + timedelta(days=365),
                quantity=-10,
                cost_price=2,
                selling_price=5,
            )

        self.assertEqual(StockBatch.objects.count(), 0)

    # -----------------------------------------------------
    # DISPENSING TESTS
    # -----------------------------------------------------

    def test_dispense_uses_fefo_order(self):
        later_batch = receive_stock(
            user=self.user,
            facility=self.facility,
            medicine=self.medicine,
            batch_number="LATER-001",
            expiry_date=self.today + timedelta(days=90),
            quantity=10,
            cost_price=2,
            selling_price=5,
        )

        earlier_batch = receive_stock(
            user=self.user,
            facility=self.facility,
            medicine=self.medicine,
            batch_number="EARLIER-001",
            expiry_date=self.today + timedelta(days=30),
            quantity=5,
            cost_price=2,
            selling_price=5,
        )

        movements = dispense_stock(
            user=self.user,
            facility=self.facility,
            medicine=self.medicine,
            quantity=7,
            reference="TEST-SALE-001",
        )

        self.assertEqual(len(movements), 2)

        # The earlier-expiring batch must be consumed first.
        self.assertEqual(movements[0].batch_id, earlier_batch.id)
        self.assertEqual(movements[0].quantity, Decimal("5"))

        self.assertEqual(movements[1].batch_id, later_batch.id)
        self.assertEqual(movements[1].quantity, Decimal("2"))

        earlier_batch.refresh_from_db()
        later_batch.refresh_from_db()

        self.assertEqual(
            earlier_batch.quantity_remaining,
            Decimal("0"),
        )

        self.assertEqual(
            earlier_batch.status,
            StockBatch.Status.EXHAUSTED,
        )

        self.assertEqual(
            later_batch.quantity_remaining,
            Decimal("8"),
        )

    def test_dispense_rejects_insufficient_stock_without_partial_changes(self):
        batch = receive_stock(
            user=self.user,
            facility=self.facility,
            medicine=self.medicine,
            batch_number="LIMITED-001",
            expiry_date=self.today + timedelta(days=365),
            quantity=5,
            cost_price=2,
            selling_price=5,
        )

        movement_count_before = StockMovement.objects.count()

        with self.assertRaises(ValidationError):
            dispense_stock(
                user=self.user,
                facility=self.facility,
                medicine=self.medicine,
                quantity=6,
            )

        batch.refresh_from_db()

        self.assertEqual(
            batch.quantity_remaining,
            Decimal("5"),
        )

        self.assertEqual(
            StockMovement.objects.count(),
            movement_count_before,
        )

    def test_dispense_rejects_quarantined_stock(self):
        batch = receive_stock(
            user=self.user,
            facility=self.facility,
            medicine=self.medicine,
            batch_number="QUARANTINE-001",
            expiry_date=self.today + timedelta(days=365),
            quantity=20,
            cost_price=2,
            selling_price=5,
        )

        batch.status = StockBatch.Status.QUARANTINED
        batch.save()

        with self.assertRaises(ValidationError):
            dispense_stock(
                user=self.user,
                facility=self.facility,
                medicine=self.medicine,
                quantity=1,
            )

        batch.refresh_from_db()

        self.assertEqual(
            batch.quantity_remaining,
            Decimal("20"),
        )

    def test_dispense_rejects_expired_stock(self):
        batch = StockBatch.objects.create(
            facility=self.facility,
            medicine=self.medicine,
            batch_number="EXPIRED-STOCK-001",
            expiry_date=self.today - timedelta(days=1),
            quantity_received=10,
            quantity_remaining=10,
            cost_price=2,
            selling_price=5,
            status=StockBatch.Status.ACTIVE,
        )

        with self.assertRaises(ValidationError):
            dispense_stock(
                user=self.user,
                facility=self.facility,
                medicine=self.medicine,
                quantity=1,
            )

        batch.refresh_from_db()

        self.assertEqual(
            batch.quantity_remaining,
            Decimal("10"),
        )

    # -----------------------------------------------------
    # ACCESS CONTROL TESTS
    # -----------------------------------------------------

    def test_user_without_facility_membership_cannot_receive_stock(self):
        unauthorized_user = User.objects.create_user(
            email="unauthorized@example.com",
            password="TestPassword123!",
        )

        with self.assertRaises(PermissionDenied):
            receive_stock(
                user=unauthorized_user,
                facility=self.facility,
                medicine=self.medicine,
                batch_number="UNAUTHORIZED-001",
                expiry_date=self.today + timedelta(days=365),
                quantity=10,
                cost_price=2,
                selling_price=5,
            )

        self.assertEqual(StockBatch.objects.count(), 0)

    def test_viewer_cannot_dispense_stock(self):
        viewer = User.objects.create_user(
            email="viewer@example.com",
            password="TestPassword123!",
        )

        OrganizationMembership.objects.create(
            organization=self.organization,
            user=viewer,
            role=OrganizationMembership.Role.MEMBER,
            status=OrganizationMembership.Status.ACTIVE,
        )

        FacilityMembership.objects.create(
            facility=self.facility,
            user=viewer,
            role=FacilityMembership.Role.VIEWER,
            status=FacilityMembership.Status.ACTIVE,
        )

        with self.assertRaises(PermissionDenied):
            dispense_stock(
                user=viewer,
                facility=self.facility,
                medicine=self.medicine,
                quantity=1,
            )

    def test_suspended_organization_member_cannot_receive_stock(self):
        suspended_user = User.objects.create_user(
            email="suspended@example.com",
            password="TestPassword123!",
        )

        OrganizationMembership.objects.create(
            organization=self.organization,
            user=suspended_user,
            role=OrganizationMembership.Role.MEMBER,
            status=OrganizationMembership.Status.SUSPENDED,
        )

        FacilityMembership.objects.create(
            facility=self.facility,
            user=suspended_user,
            role=FacilityMembership.Role.PHARMACIST,
            status=FacilityMembership.Status.ACTIVE,
        )

        with self.assertRaises(PermissionDenied):
            receive_stock(
                user=suspended_user,
                facility=self.facility,
                medicine=self.medicine,
                batch_number="SUSPENDED-001",
                expiry_date=self.today + timedelta(days=365),
                quantity=10,
                cost_price=2,
                selling_price=5,
            )

        self.assertEqual(StockBatch.objects.count(), 0)
