
import uuid

from django.conf import settings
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
