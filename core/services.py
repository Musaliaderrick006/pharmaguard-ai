
from decimal import Decimal, InvalidOperation
from datetime import date

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import (
    Facility,
    FacilityMembership,
    Medicine,
    StockBatch,
    StockMovement,
    Supplier,
)


# ---------------------------------------------------------
# SERVICE CONFIGURATION
# ---------------------------------------------------------

RECEIVE_ROLES = {
    FacilityMembership.Role.FACILITY_ADMIN,
    FacilityMembership.Role.MANAGER,
    FacilityMembership.Role.PHARMACIST,
    FacilityMembership.Role.PHARMACY_TECHNICIAN,
    FacilityMembership.Role.STOREKEEPER,
}

DISPENSE_ROLES = {
    FacilityMembership.Role.FACILITY_ADMIN,
    FacilityMembership.Role.MANAGER,
    FacilityMembership.Role.PHARMACIST,
    FacilityMembership.Role.PHARMACY_TECHNICIAN,
}


# ---------------------------------------------------------
# SHARED VALIDATION HELPERS
# ---------------------------------------------------------

def _to_decimal(value, field_name):
    """Convert a value to Decimal without silently rounding it."""

    if isinstance(value, bool):
        raise ValidationError({
            field_name: "Enter a valid numeric value."
        })

    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError({
            field_name: "Enter a valid numeric value."
        })

    if not result.is_finite():
        raise ValidationError({
            field_name: "Enter a finite numeric value."
        })

    return result


def _require_positive_quantity(value, field_name="quantity"):
    """Require a quantity greater than zero."""

    quantity = _to_decimal(value, field_name)

    if quantity <= 0:
        raise ValidationError({
            field_name: "Quantity must be greater than zero."
        })

    return quantity


def _check_facility_access(user, facility, allowed_roles):
    """
    Verify that the user has an active membership
    with an appropriate role in the requested facility.
    """

    if not user or not user.is_authenticated:
        raise PermissionDenied("Authentication is required.")

    if not user.is_active:
        raise PermissionDenied("This user account is inactive.")

    if not facility.is_active:
        raise ValidationError("This facility is inactive.")

    if not facility.organization.is_active:
        raise ValidationError("This organization is inactive.")

    membership = FacilityMembership.objects.filter(
        user=user,
        facility=facility,
        status=FacilityMembership.Status.ACTIVE,
        role__in=allowed_roles,
    ).first()

    if membership is None:
        raise PermissionDenied(
            "You do not have permission to perform this operation "
            "at this facility."
        )

    return membership


def _check_expiry_date(expiry_date):
    """Ensure stock is not received with an expired date."""

    if not isinstance(expiry_date, date):
        raise ValidationError({
            "expiry_date": "A valid expiry date is required."
        })

    if expiry_date < timezone.localdate():
        raise ValidationError({
            "expiry_date": "Expired stock cannot be received."
        })


# ---------------------------------------------------------
# 1. RECEIVE STOCK
# ---------------------------------------------------------

@transaction.atomic
def receive_stock(
    *,
    user,
    facility,
    medicine,
    batch_number,
    expiry_date,
    quantity,
    cost_price,
    selling_price,
    supplier=None,
    manufacture_date=None,
    reference="",
    notes="",
):
    """
    Receive a new medicine batch into a facility.

    Creates:
        1. A StockBatch record.
        2. A StockMovement receipt record.

    Both operations succeed or fail together.
    """

    # Check permissions.
    _check_facility_access(
        user,
        facility,
        RECEIVE_ROLES,
    )

    # Validate medicine.
    if not isinstance(medicine, Medicine):
        raise ValidationError("A valid medicine must be selected.")

    if not medicine.is_active:
        raise ValidationError("This medicine is inactive.")

    if medicine.organization_id != facility.organization_id:
        raise ValidationError(
            "This medicine does not belong to the facility's organization."
        )

    # Validate supplier.
    if supplier is not None:
        if not isinstance(supplier, Supplier):
            raise ValidationError("A valid supplier must be selected.")

        if not supplier.is_active:
            raise ValidationError("This supplier is inactive.")

        if supplier.organization_id != facility.organization_id:
            raise ValidationError(
                "This supplier does not belong to the facility's organization."
            )

    # Validate batch details.
    if not isinstance(batch_number, str) or not batch_number.strip():
        raise ValidationError({
            "batch_number": "A batch number is required."
        })

    batch_number = batch_number.strip()

    if len(batch_number) > 100:
        raise ValidationError({
            "batch_number": "Batch number cannot exceed 100 characters."
        })

    _check_expiry_date(expiry_date)

    if manufacture_date is not None:
        if not isinstance(manufacture_date, date):
            raise ValidationError({
                "manufacture_date": "Enter a valid manufacture date."
            })

        if manufacture_date > expiry_date:
            raise ValidationError({
                "manufacture_date": (
                    "Manufacture date cannot be after the expiry date."
                )
            })

    quantity = _require_positive_quantity(quantity)

    cost_price = _to_decimal(cost_price, "cost_price")
    selling_price = _to_decimal(selling_price, "selling_price")

    if cost_price < 0 or selling_price < 0:
        raise ValidationError(
            "Cost price and selling price cannot be negative."
        )

    # Create the batch.
    batch = StockBatch(
        facility=facility,
        medicine=medicine,
        supplier=supplier,
        batch_number=batch_number,
        manufacture_date=manufacture_date,
        expiry_date=expiry_date,
        quantity_received=quantity,
        quantity_remaining=quantity,
        cost_price=cost_price,
        selling_price=selling_price,
        status=StockBatch.Status.ACTIVE,
        notes=notes,
    )

    batch.full_clean()
    batch.save()

    # Record the receipt.
    movement = StockMovement(
        facility=facility,
        batch=batch,
        movement_type=StockMovement.MovementType.RECEIPT,
        quantity=quantity,
        unit_cost=cost_price,
        reference=reference,
        notes=notes,
        performed_by=user,
    )

    movement.full_clean()
    movement.save()

    return batch


# ---------------------------------------------------------
# 2. DISPENSE STOCK USING FEFO
# ---------------------------------------------------------

@transaction.atomic
def dispense_stock(
    *,
    user,
    facility,
    medicine,
    quantity,
    reference="",
    notes="",
):
    """
    Dispense medicine using First Expiry, First Out (FEFO).

    The earliest-expiring eligible batches are consumed first.

    A dispensing operation can use multiple batches.

    Returns:
        A list of StockMovement records.

    If available stock is insufficient, the entire operation
    is rolled back.
    """

    # Check permissions.
    _check_facility_access(
        user,
        facility,
        DISPENSE_ROLES,
    )

    # Validate medicine.
    if not isinstance(medicine, Medicine):
        raise ValidationError("A valid medicine must be selected.")

    if not medicine.is_active:
        raise ValidationError("This medicine is inactive.")

    if medicine.organization_id != facility.organization_id:
        raise ValidationError(
            "This medicine does not belong to the facility's organization."
        )

    quantity = _require_positive_quantity(quantity)

    today = timezone.localdate()

    # Retrieve eligible batches in FEFO order.
    #
    # select_for_update() requests row locks on databases
    # that support them, such as PostgreSQL.
    batches = list(
        StockBatch.objects.select_for_update()
        .filter(
            facility=facility,
            medicine=medicine,
            status=StockBatch.Status.ACTIVE,
            quantity_remaining__gt=0,
            expiry_date__gte=today,
        )
        .order_by(
            "expiry_date",
            "received_at",
            "pk",
        )
    )

    # Calculate available stock.
    available_quantity = sum(
        (batch.quantity_remaining for batch in batches),
        Decimal("0"),
    )

    if available_quantity < quantity:
        raise ValidationError(
            f"Insufficient eligible stock. "
            f"Requested: {quantity}. "
            f"Available: {available_quantity}."
        )

    remaining_to_dispense = quantity
    movements = []

    # Consume stock from earliest-expiring batches first.
    for batch in batches:

        if remaining_to_dispense <= 0:
            break

        quantity_to_dispense = min(
            batch.quantity_remaining,
            remaining_to_dispense,
        )

        batch.quantity_remaining -= quantity_to_dispense

        if batch.quantity_remaining == 0:
            batch.status = StockBatch.Status.EXHAUSTED

        batch.save(
            update_fields=[
                "quantity_remaining",
                "status",
                "updated_at",
            ]
        )

        # Record the movement for this batch.
        movement = StockMovement(
            facility=facility,
            batch=batch,
            movement_type=StockMovement.MovementType.DISPENSING,
            quantity=quantity_to_dispense,
            unit_cost=batch.cost_price,
            reference=reference,
            notes=notes,
            performed_by=user,
        )

        movement.full_clean()
        movement.save()

        movements.append(movement)

        remaining_to_dispense -= quantity_to_dispense

    if remaining_to_dispense != 0:
        # Defensive safeguard: do not allow partial dispensing.
        raise ValidationError(
            "The requested quantity could not be fully dispensed."
        )

    return movements
