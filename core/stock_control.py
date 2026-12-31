from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.utils import timezone

from .models import FacilityMembership as FM, StockBatch, StockMovement
from .services import _check_facility_access, _to_decimal
from .views import get_user_facility_membership

CONTROL_ROLES = {FM.Role.FACILITY_ADMIN, FM.Role.MANAGER, FM.Role.PHARMACIST}
Status = StockBatch.Status


def _locked(facility, pk):
    try:
        return StockBatch.objects.select_for_update().get(pk=pk, facility=facility)
    except (StockBatch.DoesNotExist, ValidationError, ValueError):
        raise ValidationError("Batch not found in this facility.")


def _move(user, batch, kind, quantity, reason):
    StockMovement.objects.create(
        facility=batch.facility, batch=batch, movement_type=kind,
        quantity=quantity, unit_cost=batch.cost_price, notes=reason,
        performed_by=user,
    )


@transaction.atomic
def count_stock(*, user, facility, counts, reason):
    """counts: list of (batch_id, quantity shown to user, quantity counted)."""
    _check_facility_access(user, facility, CONTROL_ROLES)
    if not reason.strip():
        raise ValidationError("Give a reason for the adjustment.")
    changed = 0
    for pk, expected, counted in counts:
        batch = _locked(facility, pk)
        counted = _to_decimal(counted, "quantity")
        if batch.quantity_remaining != _to_decimal(expected, "quantity"):
            raise ValidationError(f"{batch}: stock changed while you were counting. Count it again.")
        if counted < 0 or counted > batch.quantity_received:
            raise ValidationError(f"{batch}: enter between 0 and {batch.quantity_received}.")
        difference = counted - batch.quantity_remaining
        if not difference:
            continue
        batch.quantity_remaining = counted
        if counted == 0 and batch.status == Status.ACTIVE:
            batch.status = Status.EXHAUSTED
        elif counted > 0 and batch.status == Status.EXHAUSTED:
            batch.status = Status.ACTIVE
        batch.save()
        kind = (StockMovement.MovementType.ADJUSTMENT_IN if difference > 0
                else StockMovement.MovementType.ADJUSTMENT_OUT)
        _move(user, batch, kind, abs(difference), reason)
        changed += 1
    return changed


@transaction.atomic
def batch_action(*, user, facility, batch_id, action, reason):
    _check_facility_access(user, facility, CONTROL_ROLES)
    if not reason.strip():
        raise ValidationError("Give a reason.")
    batch = _locked(facility, batch_id)
    if batch.quantity_remaining <= 0:
        raise ValidationError("This batch has no stock left.")
    if action == "quarantine" and batch.status != Status.RECALLED:
        batch.status = Status.QUARANTINED
    elif action == "release" and batch.status == Status.QUARANTINED:
        if batch.expiry_date < timezone.localdate():
            raise ValidationError("Expired stock cannot be released.")
        batch.status = Status.ACTIVE
    elif action == "recall":
        batch.status = Status.RECALLED
    elif action == "dispose":
        _move(user, batch, StockMovement.MovementType.DISPOSAL, batch.quantity_remaining, reason)
        batch.quantity_remaining = 0
        batch.status = Status.EXHAUSTED
    else:
        raise ValidationError("That action is not allowed for this batch.")
    stamp = f"{timezone.localtime():%d %b %Y %H:%M} {user.email}: {action}. {reason}"
    batch.notes = f"{batch.notes}\n{stamp}".strip()
    batch.save()


def _context(membership, **extra):
    return {"membership": membership,
            "can_control": membership.role in CONTROL_ROLES, **extra}


@login_required
def stock_count(request):
    membership = get_user_facility_membership(request.user)
    if not membership or membership.role not in CONTROL_ROLES:
        return HttpResponseForbidden("You cannot adjust stock.")
    if request.method == "POST":
        p = request.POST
        counts = [(pk, p.get(f"expected_{pk}"), p[f"counted_{pk}"])
                  for pk in p.getlist("batch") if p.get(f"counted_{pk}", "").strip()]
        try:
            from .safety import submit_counts
            result = submit_counts(user=request.user, facility=membership.facility,
                            counts=counts, reason=p.get("reason", ""))
            messages.success(request, result)
        except (ValidationError, PermissionDenied) as exc:
            messages.error(request, " ".join(getattr(exc, "messages", [str(exc)])))
        return redirect("core:stock_count")
    q = request.GET.get("q", "").strip()
    batches = StockBatch.objects.filter(facility=membership.facility).select_related("medicine")
    if q:
        batches = batches.filter(medicine__generic_name__icontains=q)
    else:
        batches = batches.filter(quantity_remaining__gt=0)
    return render(request, "core/stock_count.html", _context(membership, batches=batches, q=q))


@login_required
def expiry_management(request):
    membership = get_user_facility_membership(request.user)
    if not membership:
        return HttpResponseForbidden("You do not have access to a pharmacy facility.")
    if request.method == "POST":
        try:
            batch_action(user=request.user, facility=membership.facility,
                         batch_id=request.POST.get("batch"),
                         action=request.POST.get("action"),
                         reason=request.POST.get("reason", ""))
            messages.success(request, "Batch updated.")
        except (ValidationError, PermissionDenied) as exc:
            messages.error(request, " ".join(getattr(exc, "messages", [str(exc)])))
        return redirect(request.get_full_path())
    today = timezone.localdate()
    view = request.GET.get("view", "90")
    batches = StockBatch.objects.filter(
        facility=membership.facility, quantity_remaining__gt=0
    ).select_related("medicine")
    if view == "expired":
        batches = batches.filter(expiry_date__lt=today)
    elif view in ("quarantined", "recalled"):
        batches = batches.filter(status=view)
    else:
        view = view if view in ("7", "30", "60", "90") else "90"
        batches = batches.filter(expiry_date__range=(today, today + timedelta(days=int(view))))
    value = sum(b.quantity_remaining * b.cost_price for b in batches)
    views = [("expired", "Expired"), ("7", "7 days"), ("30", "30 days"), ("60", "60 days"),
             ("90", "90 days"), ("quarantined", "Quarantined"), ("recalled", "Recalled")]
    return render(request, "core/expiry.html", _context(
        membership, batches=batches, view=view, views=views, value=value, today=today))
