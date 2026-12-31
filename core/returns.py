import uuid
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from .models import Sale, SaleReturn, StockBatch, StockMovement, SupplierReturn
from .sales import money
from .services import _require_positive_quantity, _to_decimal
from .stock_control import CONTROL_ROLES
from .views import get_user_facility_membership

Status = StockBatch.Status


def move(batch, kind, quantity, user, reference, reason):
    StockMovement.objects.create(
        facility=batch.facility, batch=batch, movement_type=kind, quantity=quantity,
        unit_cost=batch.cost_price, reference=reference, notes=reason, performed_by=user)


@transaction.atomic
def customer_return(*, user, sale, quantities, restock, reason, token):
    """quantities: {sale item id: quantity returned}."""
    sale = Sale.objects.select_for_update().get(pk=sale.pk)
    if SaleReturn.objects.filter(token=token).exists():
        return
    if not reason.strip():
        raise ValidationError("Give a reason for the return.")
    if not quantities:
        raise ValidationError("Enter a quantity to return.")
    for item in sale.items.select_related("batch"):
        if item.pk not in quantities:
            continue
        quantity = _require_positive_quantity(quantities[item.pk])
        done = item.returns.aggregate(q=Sum("quantity"), r=Sum("refund"))
        already, refunded = done["q"] or 0, done["r"] or Decimal("0")
        if already + quantity > item.quantity:
            raise ValidationError(f"Only {item.quantity - already} can still be returned.")
        # The last return takes the remainder so rounding never over-refunds.
        refund = (item.line_total - refunded if already + quantity == item.quantity
                  else money(item.line_total * quantity / item.quantity))
        if restock:
            batch = StockBatch.objects.select_for_update().get(pk=item.batch_id)
            if batch.expiry_date < timezone.localdate() or batch.status not in (Status.ACTIVE, Status.EXHAUSTED):
                raise ValidationError("That batch is not saleable. Untick the restock box.")
            batch.quantity_remaining += quantity
            batch.status = Status.ACTIVE
            batch.save()
            move(batch, StockMovement.MovementType.RETURN_IN, quantity, user, sale.number, reason)
        SaleReturn.objects.create(token=token, item=item, quantity=quantity, refund=refund,
                                  restocked=restock, reason=reason, recorded_by=user)


@transaction.atomic
def supplier_return(*, user, facility, batch_id, quantity, credit, credit_note, reason, token):
    batch = StockBatch.objects.select_for_update().get(pk=batch_id, facility=facility)
    if SupplierReturn.objects.filter(token=token).exists():
        return
    quantity = _require_positive_quantity(quantity)
    credit = _to_decimal(credit or "0", "credit")
    if not reason.strip():
        raise ValidationError("Give a reason for the return.")
    if quantity > batch.quantity_remaining:
        raise ValidationError("There is not enough stock in that batch.")
    if credit < 0 or credit > quantity * batch.cost_price:
        raise ValidationError("The credit cannot exceed what the returned stock cost.")
    batch.quantity_remaining -= quantity
    if not batch.quantity_remaining and batch.status == Status.ACTIVE:
        batch.status = Status.EXHAUSTED
    batch.save()
    SupplierReturn.objects.create(token=token, batch=batch, quantity=quantity, credit=credit,
                                  credit_note=credit_note, reason=reason, recorded_by=user)
    move(batch, StockMovement.MovementType.RETURN_OUT, quantity, user, credit_note, reason)


def errors(exc):
    return " ".join(getattr(exc, "messages", [str(exc)]))


@login_required
def sale_return(request, pk):
    membership = get_user_facility_membership(request.user)
    if not membership or membership.role not in CONTROL_ROLES:
        return HttpResponseForbidden("A pharmacist or manager must approve returns.")
    sale = get_object_or_404(Sale, pk=pk, facility=membership.facility)
    items = list(sale.items.select_related("batch__medicine"))
    if request.method == "POST":
        data = request.POST
        try:
            quantities = {i.pk: data[f"qty_{i.pk}"] for i in items if data.get(f"qty_{i.pk}", "").strip()}
            customer_return(user=request.user, sale=sale, quantities=quantities,
                            restock="restock" in data, reason=data.get("reason", ""),
                            token=uuid.UUID(data.get("token", "")))
            messages.success(request, "Return recorded. Give the refund shown below.")
        except (ValidationError, PermissionDenied) as exc:
            messages.error(request, errors(exc))
        except (ValueError, IntegrityError):
            messages.error(request, "Check the entries and try again.")
        return redirect("core:sale_return", pk=sale.pk)
    return render(request, "core/sale_return.html", {
        "membership": membership, "sale": sale, "items": items, "token": uuid.uuid4(),
        "past": SaleReturn.objects.filter(item__sale=sale).select_related("item__batch__medicine")})


@login_required
def supplier_returns(request):
    membership = get_user_facility_membership(request.user)
    if not membership or membership.role not in CONTROL_ROLES:
        return HttpResponseForbidden("You cannot return stock to suppliers.")
    facility = membership.facility
    if request.method == "POST":
        data = request.POST
        try:
            supplier_return(user=request.user, facility=facility,
                            batch_id=uuid.UUID(data.get("batch", "")), quantity=data.get("quantity"),
                            credit=data.get("credit"), credit_note=data.get("credit_note", "").strip(),
                            reason=data.get("reason", ""), token=uuid.UUID(data.get("token", "")))
            messages.success(request, "Supplier return recorded.")
        except ValidationError as exc:
            messages.error(request, errors(exc))
        except (ValueError, IntegrityError, StockBatch.DoesNotExist):
            messages.error(request, "Check the entries and try again.")
        return redirect("core:supplier_returns")
    return render(request, "core/supplier_returns.html", {
        "membership": membership, "token": uuid.uuid4(),
        "batches": StockBatch.objects.filter(facility=facility, quantity_remaining__gt=0).select_related("medicine", "supplier"),
        "past": SupplierReturn.objects.filter(batch__facility=facility).select_related("batch__medicine")[:100]})
