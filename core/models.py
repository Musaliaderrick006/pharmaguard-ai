
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class Organization(models.Model):
    """A pharmacy business or healthcare organization."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    name = models.CharField(max_length=200)
    legal_name = models.CharField(max_length=255, blank=True)
    registration_number = models.CharField(max_length=100, blank=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_organizations",
    )

    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class OrganizationMembership(models.Model):
    """Defines a user's membership and role within an organization."""

    class Role(models.TextChoices):
        OWNER = "owner", "Owner"
        ADMIN = "admin", "Administrator"
        MEMBER = "member", "Member"

    class Status(models.TextChoices):
        INVITED = "invited", "Invited"
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="memberships",
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="organization_memberships",
    )

    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.MEMBER,
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.ACTIVE,
    )

    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sent_organization_invitations",
    )

    joined_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["organization", "user"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "user"],
                name="unique_org_user_membership",
            )
        ]
        indexes = [
            models.Index(
                fields=["organization", "status"],
                name="org_member_status_idx",
            ),
            models.Index(
                fields=["user", "status"],
                name="user_org_status_idx",
            ),
        ]

    def __str__(self):
        return f"{self.user} - {self.organization} ({self.role})"


class Facility(models.Model):
    """A pharmacy, clinic, hospital or central store belonging to an organization."""

    class FacilityType(models.TextChoices):
        RETAIL_PHARMACY = "retail_pharmacy", "Retail Pharmacy"
        CLINIC = "clinic", "Clinic"
        HOSPITAL = "hospital", "Hospital"
        CENTRAL_STORE = "central_store", "Central Store"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        related_name="facilities",
    )

    name = models.CharField(max_length=200)
    code = models.CharField(max_length=50)

    facility_type = models.CharField(
        max_length=30,
        choices=FacilityType.choices,
        default=FacilityType.RETAIL_PHARMACY,
    )

    phone_number = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    address = models.TextField(blank=True)
    city = models.CharField(max_length=100, blank=True)
    county = models.CharField(max_length=100, blank=True)
    country = models.CharField(max_length=100, default="Kenya")

    currency = models.CharField(max_length=3, default="KES")
    timezone = models.CharField(max_length=64, default="Africa/Nairobi")

    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "code"],
                name="unique_org_facility_code",
            )
        ]
        indexes = [
            models.Index(
                fields=["organization", "facility_type"],
                name="facility_org_type_idx",
            ),
            models.Index(
                fields=["organization", "is_active"],
                name="facility_org_active_idx",
            ),
        ]

    def __str__(self):
        return f"{self.name} ({self.code})"


class FacilityMembership(models.Model):
    """Defines what a user can do within a particular facility."""

    class Role(models.TextChoices):
        FACILITY_ADMIN = "facility_admin", "Facility Administrator"
        MANAGER = "manager", "Manager"
        PHARMACIST = "pharmacist", "Pharmacist"
        PHARMACY_TECHNICIAN = "pharmacy_technician", "Pharmacy Technician"
        PRESCRIBER = "prescriber", "Prescriber"
        STOREKEEPER = "storekeeper", "Storekeeper"
        CASHIER = "cashier", "Cashier"
        ACCOUNTANT = "accountant", "Accountant"
        AUDITOR = "auditor", "Auditor"
        VIEWER = "viewer", "Viewer"

    class Status(models.TextChoices):
        INVITED = "invited", "Invited"
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    facility = models.ForeignKey(
        Facility,
        on_delete=models.CASCADE,
        related_name="memberships",
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="facility_memberships",
    )

    role = models.CharField(
        max_length=30,
        choices=Role.choices,
        default=Role.VIEWER,
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.ACTIVE,
    )

    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sent_facility_invitations",
    )

    joined_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["facility", "user"]
        constraints = [
            models.UniqueConstraint(
                fields=["facility", "user"],
                name="unique_facility_user_member",
            )
        ]
        indexes = [
            models.Index(
                fields=["facility", "status"],
                name="facility_member_status_idx",
            ),
            models.Index(
                fields=["user", "status"],
                name="user_facility_status_idx",
            ),
        ]

    def __str__(self):
        return f"{self.user} - {self.facility} ({self.role})"


class Medicine(models.Model):
    """Organization-wide medicine catalogue."""

    class DosageForm(models.TextChoices):
        TABLET = "tablet", "Tablet"
        CAPSULE = "capsule", "Capsule"
        SYRUP = "syrup", "Syrup"
        SUSPENSION = "suspension", "Suspension"
        INJECTION = "injection", "Injection"
        CREAM = "cream", "Cream"
        OINTMENT = "ointment", "Ointment"
        DROPS = "drops", "Drops"
        INHALER = "inhaler", "Inhaler"
        OTHER = "other", "Other"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="medicines",
    )

    generic_name = models.CharField(max_length=255)
    brand_name = models.CharField(max_length=255, blank=True)
    strength = models.CharField(max_length=100, blank=True)

    dosage_form = models.CharField(
        max_length=30,
        choices=DosageForm.choices,
        default=DosageForm.OTHER,
    )

    active_ingredient = models.CharField(max_length=255, blank=True)
    therapeutic_class = models.CharField(max_length=150, blank=True)
    unit_of_measure = models.CharField(max_length=50, default="unit")

    requires_prescription = models.BooleanField(default=False)
    is_controlled = models.BooleanField(default=False)
    is_high_alert = models.BooleanField(default=False)
    requires_cold_chain = models.BooleanField(default=False)

    barcode = models.CharField(max_length=100, blank=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["generic_name", "brand_name"]
        indexes = [
            models.Index(fields=["organization", "generic_name"]),
            models.Index(fields=["organization", "is_active"]),
        ]

    def __str__(self):
        name = self.brand_name or self.generic_name
        return f"{name} {self.strength}".strip()


class Supplier(models.Model):
    """Medicine and medical-supply suppliers."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="suppliers",
    )

    name = models.CharField(max_length=255)
    contact_person = models.CharField(max_length=150, blank=True)
    phone_number = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    address = models.TextField(blank=True)
    city = models.CharField(max_length=100, blank=True)
    kra_pin = models.CharField(max_length=30, blank=True)

    notes = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        indexes = [
            models.Index(fields=["organization", "name"]),
            models.Index(fields=["organization", "is_active"]),
        ]

    def __str__(self):
        return self.name


class FacilityMedicineSetting(models.Model):
    """Facility-specific stock settings for a medicine."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    facility = models.ForeignKey(
        Facility,
        on_delete=models.CASCADE,
        related_name="medicine_settings",
    )

    medicine = models.ForeignKey(
        Medicine,
        on_delete=models.CASCADE,
        related_name="facility_settings",
    )

    reorder_level = models.DecimalField(
        max_digits=12,
        decimal_places=3,
        default=0,
    )

    maximum_stock_level = models.DecimalField(
        max_digits=12,
        decimal_places=3,
        null=True,
        blank=True,
    )

    storage_location = models.CharField(max_length=100, blank=True)

    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["medicine__generic_name"]
        constraints = [
            models.UniqueConstraint(
                fields=["facility", "medicine"],
                name="unique_facility_medicine_setting",
            )
        ]
        indexes = [
            models.Index(fields=["facility", "is_active"]),
        ]

    def clean(self):
        super().clean()

        if self.facility_id and self.medicine_id:
            if self.facility.organization_id != self.medicine.organization_id:
                raise ValidationError({
                    "medicine": (
                        "This medicine does not belong to the facility's organization."
                    )
                })

        if self.reorder_level is not None and self.reorder_level < 0:
            raise ValidationError({
                "reorder_level": "Reorder level cannot be negative."
            })

        if self.maximum_stock_level is not None:
            if self.maximum_stock_level < 0:
                raise ValidationError({
                    "maximum_stock_level": (
                        "Maximum stock level cannot be negative."
                    )
                })

            if self.maximum_stock_level < self.reorder_level:
                raise ValidationError({
                    "maximum_stock_level": (
                        "Maximum stock level cannot be below the reorder level."
                    )
                })

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.medicine} - {self.facility}"


class StockBatch(models.Model):
    """A traceable batch of medicine held by a facility."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        QUARANTINED = "quarantined", "Quarantined"
        EXHAUSTED = "exhausted", "Exhausted"
        EXPIRED = "expired", "Expired"
        RECALLED = "recalled", "Recalled"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    facility = models.ForeignKey(
        Facility,
        on_delete=models.PROTECT,
        related_name="stock_batches",
    )

    medicine = models.ForeignKey(
        Medicine,
        on_delete=models.PROTECT,
        related_name="stock_batches",
    )

    supplier = models.ForeignKey(
        Supplier,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="stock_batches",
    )

    batch_number = models.CharField(max_length=100)
    manufacture_date = models.DateField(null=True, blank=True)
    expiry_date = models.DateField()

    quantity_received = models.DecimalField(
        max_digits=12,
        decimal_places=3,
    )

    quantity_remaining = models.DecimalField(
        max_digits=12,
        decimal_places=3,
    )

    cost_price = models.DecimalField(
        max_digits=14,
        decimal_places=2,
    )

    selling_price = models.DecimalField(
        max_digits=14,
        decimal_places=2,
    )

    received_at = models.DateTimeField(auto_now_add=True)

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.ACTIVE,
    )

    notes = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["expiry_date", "batch_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["facility", "medicine", "batch_number"],
                name="unique_facility_medicine_batch",
            ),
            models.CheckConstraint(
                condition=models.Q(quantity_received__gte=0),
                name="batch_received_nonnegative",
            ),
            models.CheckConstraint(
                condition=models.Q(quantity_remaining__gte=0),
                name="batch_remaining_nonnegative",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    quantity_remaining__lte=models.F("quantity_received")
                ),
                name="batch_remaining_not_above_received",
            ),
            models.CheckConstraint(
                condition=models.Q(cost_price__gte=0),
                name="batch_cost_nonnegative",
            ),
            models.CheckConstraint(
                condition=models.Q(selling_price__gte=0),
                name="batch_selling_nonnegative",
            ),
        ]
        indexes = [
            models.Index(fields=["facility", "expiry_date"]),
            models.Index(fields=["facility", "medicine", "status"]),
            models.Index(fields=["status", "expiry_date"]),
        ]

    def clean(self):
        super().clean()

        if self.facility_id and self.medicine_id:
            if self.facility.organization_id != self.medicine.organization_id:
                raise ValidationError({
                    "medicine": (
                        "This medicine does not belong to the facility's organization."
                    )
                })

        if self.facility_id and self.supplier_id:
            if self.facility.organization_id != self.supplier.organization_id:
                raise ValidationError({
                    "supplier": (
                        "This supplier does not belong to the facility's organization."
                    )
                })

        if self.manufacture_date and self.expiry_date:
            if self.manufacture_date > self.expiry_date:
                raise ValidationError({
                    "manufacture_date": (
                        "Manufacture date cannot be after the expiry date."
                    )
                })

        if self.quantity_received is not None and self.quantity_received < 0:
            raise ValidationError({
                "quantity_received": "Received quantity cannot be negative."
            })

        if self.quantity_remaining is not None:
            if self.quantity_remaining < 0:
                raise ValidationError({
                    "quantity_remaining": "Remaining quantity cannot be negative."
                })

            if (
                self.quantity_received is not None
                and self.quantity_remaining > self.quantity_received
            ):
                raise ValidationError({
                    "quantity_remaining": (
                        "Remaining quantity cannot exceed received quantity."
                    )
                })

        if self.cost_price is not None and self.cost_price < 0:
            raise ValidationError({
                "cost_price": "Cost price cannot be negative."
            })

        if self.selling_price is not None and self.selling_price < 0:
            raise ValidationError({
                "selling_price": "Selling price cannot be negative."
            })

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.medicine} - {self.batch_number}"


class StockMovement(models.Model):
    """Audit trail of every change to facility stock."""

    class MovementType(models.TextChoices):
        RECEIPT = "receipt", "Stock Receipt"
        DISPENSING = "dispensing", "Dispensing"
        ADJUSTMENT_IN = "adjustment_in", "Positive Adjustment"
        ADJUSTMENT_OUT = "adjustment_out", "Negative Adjustment"
        TRANSFER_IN = "transfer_in", "Transfer In"
        TRANSFER_OUT = "transfer_out", "Transfer Out"
        DISPOSAL = "disposal", "Disposal"
        RETURN_IN = "return_in", "Return to Stock"
        RETURN_OUT = "return_out", "Return to Supplier"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    facility = models.ForeignKey(
        Facility,
        on_delete=models.PROTECT,
        related_name="stock_movements",
    )

    batch = models.ForeignKey(
        StockBatch,
        on_delete=models.PROTECT,
        related_name="movements",
    )

    movement_type = models.CharField(
        max_length=30,
        choices=MovementType.choices,
    )

    quantity = models.DecimalField(
        max_digits=12,
        decimal_places=3,
    )

    unit_cost = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0,
    )

    reference = models.CharField(max_length=100, blank=True)
    notes = models.TextField(blank=True)

    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="stock_movements",
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["facility", "created_at"]),
            models.Index(fields=["batch", "created_at"]),
            models.Index(fields=["movement_type", "created_at"]),
        ]

    def clean(self):
        super().clean()

        if self.facility_id and self.batch_id:
            if self.batch.facility_id != self.facility_id:
                raise ValidationError({
                    "batch": (
                        "This batch does not belong to the selected facility."
                    )
                })

        if self.quantity is not None and self.quantity <= 0:
            raise ValidationError({
                "quantity": "Movement quantity must be greater than zero."
            })

        if self.unit_cost is not None and self.unit_cost < 0:
            raise ValidationError({
                "unit_cost": "Unit cost cannot be negative."
            })

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.get_movement_type_display()} - {self.batch}"


class Sale(models.Model):
    class Payment(models.TextChoices):
        CASH = "cash", "Cash"
        MPESA = "mpesa", "M-Pesa"
        CARD = "card", "Card"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    token = models.UUIDField(unique=True, editable=False)
    number = models.CharField(max_length=30, unique=True)
    facility = models.ForeignKey(Facility, on_delete=models.PROTECT, related_name="sales")
    cashier = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="sales")
    payment_method = models.CharField(max_length=10, choices=Payment.choices)
    payment_reference = models.CharField(max_length=50, blank=True)
    prescription_reference = models.CharField(max_length=100, blank=True)
    total = models.DecimalField(max_digits=14, decimal_places=2)
    discount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    amount_paid = models.DecimalField(max_digits=14, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    @property
    def change(self):
        return self.amount_paid - self.total


class SaleItem(models.Model):
    sale = models.ForeignKey(Sale, on_delete=models.PROTECT, related_name="items")
    batch = models.ForeignKey(StockBatch, on_delete=models.PROTECT, related_name="sale_items")
    quantity = models.DecimalField(max_digits=12, decimal_places=3)
    unit_price = models.DecimalField(max_digits=14, decimal_places=2)
    line_total = models.DecimalField(max_digits=14, decimal_places=2)


class PurchaseOrder(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Awaiting approval"
        APPROVED = "approved", "Approved"
        RECEIVED = "received", "Fully received"
        CANCELLED = "cancelled", "Cancelled"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    number = models.CharField(max_length=30, unique=True)
    facility = models.ForeignKey(Facility, on_delete=models.PROTECT, related_name="purchase_orders")
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="purchase_orders")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class PurchaseOrderItem(models.Model):
    order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="items")
    medicine = models.ForeignKey(Medicine, on_delete=models.PROTECT, related_name="+")
    quantity = models.DecimalField(max_digits=12, decimal_places=3)
    unit_price = models.DecimalField(max_digits=14, decimal_places=2)
    received = models.DecimalField(max_digits=12, decimal_places=3, default=0)

    @property
    def outstanding(self):
        return self.quantity - self.received


class SupplierInvoice(models.Model):
    order = models.ForeignKey(PurchaseOrder, on_delete=models.PROTECT, related_name="invoices")
    number = models.CharField(max_length=60)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    paid = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["order", "number"], name="unique_order_invoice")]

    @property
    def balance(self):
        return self.amount - self.paid


class SupplierPayment(models.Model):
    invoice = models.ForeignKey(SupplierInvoice, on_delete=models.PROTECT, related_name="payments")
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    reference = models.CharField(max_length=60)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)


class Patient(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    facility = models.ForeignKey(Facility, on_delete=models.PROTECT, related_name="patients")
    full_name = models.CharField(max_length=200)
    date_of_birth = models.DateField(null=True, blank=True)
    phone_number = models.CharField(max_length=30, blank=True)
    allergies = models.TextField(blank=True, help_text="One per line. Write 'None known' if checked.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["full_name"]


class PatientAccessLog(models.Model):
    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="access_log")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)


class Prescription(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Awaiting review"
        APPROVED = "approved", "Approved"
        COMPLETED = "completed", "Fully dispensed"
        REJECTED = "rejected", "Rejected"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    number = models.CharField(max_length=30, unique=True)
    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="prescriptions")
    prescriber_name = models.CharField(max_length=200)
    prescriber_registration = models.CharField(max_length=60, blank=True)
    written_on = models.DateField()
    valid_until = models.DateField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class PrescriptionItem(models.Model):
    prescription = models.ForeignKey(Prescription, on_delete=models.CASCADE, related_name="items")
    medicine = models.ForeignKey(Medicine, on_delete=models.PROTECT, related_name="+")
    directions = models.CharField(max_length=255, help_text="Dose, frequency and duration")
    quantity = models.DecimalField(max_digits=12, decimal_places=3)
    dispensed = models.DecimalField(max_digits=12, decimal_places=3, default=0)

    @property
    def outstanding(self):
        return self.quantity - self.dispensed


class Expense(models.Model):
    class Category(models.TextChoices):
        RENT = "rent", "Rent"
        SALARIES = "salaries", "Salaries"
        UTILITIES = "utilities", "Utilities"
        LICENCES = "licences", "Licences and fees"
        TRANSPORT = "transport", "Transport"
        OTHER = "other", "Other"

    facility = models.ForeignKey(Facility, on_delete=models.PROTECT, related_name="expenses")
    date = models.DateField()
    category = models.CharField(max_length=20, choices=Category.choices)
    description = models.CharField(max_length=200)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    voided = models.BooleanField(default=False)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "-created_at"]


class AuditLog(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name="audit_log")
    facility = models.ForeignKey(Facility, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    action = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class StockTransfer(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    source_batch = models.ForeignKey(StockBatch, on_delete=models.PROTECT, related_name="transfers_out")
    destination = models.ForeignKey(Facility, on_delete=models.PROTECT, related_name="transfers_in")
    quantity = models.DecimalField(max_digits=12, decimal_places=3)
    received_quantity = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    note = models.CharField(max_length=255, blank=True)
    sent_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class SaleReturn(models.Model):
    token = models.UUIDField()
    item = models.ForeignKey(SaleItem, on_delete=models.PROTECT, related_name="returns")
    quantity = models.DecimalField(max_digits=12, decimal_places=3)
    refund = models.DecimalField(max_digits=14, decimal_places=2)
    restocked = models.BooleanField(default=False)
    reason = models.CharField(max_length=255)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["token", "item"], name="unique_return_submit")]


class SupplierReturn(models.Model):
    token = models.UUIDField(unique=True)
    batch = models.ForeignKey(StockBatch, on_delete=models.PROTECT, related_name="supplier_returns")
    quantity = models.DecimalField(max_digits=12, decimal_places=3)
    credit = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    credit_note = models.CharField(max_length=60, blank=True)
    reason = models.CharField(max_length=255)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class AdjustmentRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Waiting for approval"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    batch = models.ForeignKey(StockBatch, on_delete=models.PROTECT, related_name="adjustment_requests")
    expected = models.DecimalField(max_digits=12, decimal_places=3)
    counted = models.DecimalField(max_digits=12, decimal_places=3)
    reason = models.CharField(max_length=255)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class TransferRequest(models.Model):
    requester = models.ForeignKey(Facility, on_delete=models.PROTECT, related_name="transfer_requests_made")
    source = models.ForeignKey(Facility, on_delete=models.PROTECT, related_name="transfer_requests_received")
    medicine = models.ForeignKey(Medicine, on_delete=models.PROTECT, related_name="+")
    quantity = models.DecimalField(max_digits=12, decimal_places=3)
    status = models.CharField(max_length=10, default="open")
    transfer = models.ForeignKey(StockTransfer, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
