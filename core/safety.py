import uuid
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import redirect, render
from django.utils import timezone

from .models import (AdjustmentRequest, Facility, FacilityMembership as FM, Medicine, Sale,
                     Prescription, StockBatch, StockMovement, TransferRequest)
from .services import RECEIVE_ROLES, _check_facility_access, _require_positive_quantity, _to_decimal
from .stock_control import CONTROL_ROLES, count_stock
from .transfers import send
from .views import get_user_facility_membership


class LoginLimitMiddleware:
    """Five wrong passwords for an email from one address blocks it for 15 minutes."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method != "POST" or request.path != "/accounts/login/":
            return self.get_response(request)
        key = "login:{}:{}".format(request.META.get("REMOTE_ADDR"),
                                   request.POST.get("username", "").strip().lower()[:100]).replace(" ", "")
        if cache.get(key, 0) >= 5:
            return HttpResponse("Too many failed logins. Try again in 15 minutes.", status=429)
        response = self.get_response(request)
        if response.status_code == 302:
            cache.delete(key)
        else:
            cache.set(key, cache.get(key, 0) + 1, 900)
        return response


def second_approver_exists(facility, user):
    return FM.objects.filter(facility=facility, role__in=CONTROL_ROLES, status=FM.Status.ACTIVE,
                             user__is_active=True).exclude(user=user).exists()


@transaction.atomic
def submit_counts(*, user, facility, counts, reason):
    """Return a message. Changes wait for a second person when the facility has one."""
    _check_facility_access(user, facility, CONTROL_ROLES)
    if not second_approver_exists(facility, user):
        n = count_stock(user=user, facility=facility, counts=counts, reason=reason)
        return f"{n} batch(es) adjusted (no second approver in this facility)."
    if not reason.strip():
        raise ValidationError("Give a reason for the adjustment.")
    made = 0
    for pk, expected, counted in counts:
        batch = StockBatch.objects.get(pk=pk, facility=facility)
        counted, expected = _to_decimal(counted, "quantity"), _to_decimal(expected, "quantity")
        if counted < 0 or counted > batch.quantity_received:
            raise ValidationError(f"{batch}: enter between 0 and {batch.quantity_received}.")
        if counted != expected:
            AdjustmentRequest.objects.create(batch=batch, expected=expected, counted=counted,
                                             reason=reason[:255], requested_by=user)
            made += 1
    return f"{made} change(s) sent for approval."


@transaction.atomic
def decide(*, user, facility, pk, approve):
    _check_facility_access(user, facility, CONTROL_ROLES)
    item = AdjustmentRequest.objects.select_for_update().get(
        pk=pk, batch__facility=facility, status=AdjustmentRequest.Status.PENDING)
    if item.requested_by == user:
        raise ValidationError("Someone else must approve your adjustment.")
    if approve:
        count_stock(user=user, facility=facility, counts=[(item.batch_id, item.expected, item.counted)],
                    reason=f"{item.reason} (requested by {item.requested_by.email})")
    item.status = item.Status.APPROVED if approve else item.Status.REJECTED
    item.decided_by = user
    item.save()


def errors(exc):
    return " ".join(getattr(exc, "messages", [str(exc)]))


@login_required
def approvals(request):
    membership = get_user_facility_membership(request.user)
    if not membership or membership.role not in CONTROL_ROLES:
        return HttpResponseForbidden("You cannot approve adjustments.")
    if request.method == "POST":
        try:
            decide(user=request.user, facility=membership.facility, pk=int(request.POST.get("id", "")),
                   approve=request.POST.get("action") == "approve")
            messages.success(request, "Saved.")
        except (ValidationError, PermissionDenied) as exc:
            messages.error(request, errors(exc))
        except (ValueError, AdjustmentRequest.DoesNotExist):
            messages.error(request, "That request is no longer waiting.")
        return redirect("core:approvals")
    return render(request, "core/approvals.html", {
        "membership": membership,
        "items": AdjustmentRequest.objects.filter(batch__facility=membership.facility)
        .select_related("batch__medicine", "requested_by")[:100]})


@transaction.atomic
def answer_request(*, user, facility, pk, batch_id):
    _check_facility_access(user, facility, CONTROL_ROLES)
    item = TransferRequest.objects.select_for_update().get(pk=pk, source=facility, status="open")
    if batch_id:
        batch = StockBatch.objects.get(pk=batch_id, facility=facility, medicine=item.medicine)
        item.transfer = send(user=user, source=facility, destination=item.requester,
                             batch_id=batch.pk, quantity=min(item.quantity, batch.quantity_remaining))
        item.status = "sent"
    else:
        item.status = "declined"
    item.save()


@login_required
def transfer_requests(request):
    membership = get_user_facility_membership(request.user)
    if not membership or membership.role not in RECEIVE_ROLES:
        return HttpResponseForbidden("You cannot request stock.")
    facility = membership.facility
    others = Facility.objects.filter(organization=facility.organization, is_active=True).exclude(pk=facility.pk)
    medicines = Medicine.objects.filter(organization=facility.organization, is_active=True)
    if request.method == "POST":
        data = request.POST
        try:
            if data.get("action") == "ask":
                TransferRequest.objects.create(
                    requester=facility, source=others.get(pk=uuid.UUID(data.get("source", ""))),
                    medicine=medicines.get(pk=uuid.UUID(data.get("medicine", ""))),
                    quantity=_require_positive_quantity(data.get("quantity")), requested_by=request.user)
            else:
                batch = data.get("batch") if data.get("action") == "send" else None
                if data.get("action") == "send" and not batch:
                    raise ValidationError("Choose a batch to send.")
                answer_request(user=request.user, facility=facility, pk=int(data.get("id", "")),
                               batch_id=uuid.UUID(batch) if batch else None)
            messages.success(request, "Saved.")
        except (ValidationError, PermissionDenied) as exc:
            messages.error(request, errors(exc))
        except (ValueError, Facility.DoesNotExist, Medicine.DoesNotExist,
                StockBatch.DoesNotExist, TransferRequest.DoesNotExist):
            messages.error(request, "Check the entries and try again.")
        return redirect("core:transfer_requests")
    incoming = list(TransferRequest.objects.filter(source=facility).select_related("medicine", "requester")[:50])
    for item in incoming:
        item.batches = StockBatch.objects.filter(
            facility=facility, medicine=item.medicine, status=StockBatch.Status.ACTIVE,
            quantity_remaining__gt=0, expiry_date__gte=timezone.localdate()).order_by("expiry_date")
    return render(request, "core/transfer_requests.html", {
        "membership": membership, "others": others, "medicines": medicines, "incoming": incoming,
        "mine": TransferRequest.objects.filter(requester=facility).select_related("medicine", "source")[:50]})


@login_required
def controlled_register(request):
    membership = get_user_facility_membership(request.user)
    if not membership or membership.role not in CONTROL_ROLES | {FM.Role.AUDITOR}:
        return HttpResponseForbidden("You cannot view the controlled register.")
    facility = membership.facility
    moves = StockMovement.objects.filter(
        facility=facility, batch__medicine__is_controlled=True
    ).select_related("batch__medicine", "performed_by").order_by("created_at")
    incoming = {"receipt", "adjustment_in", "transfer_in", "return_in"}
    numbers = dict(Sale.objects.filter(facility=facility).values_list("number", "prescription_reference"))
    patients = {p.number: p for p in Prescription.objects.filter(
        patient__facility=facility).select_related("patient")}
    balances, rows = {}, []
    for m in moves:
        key = m.batch.medicine_id
        balances[key] = balances.get(key, Decimal("0")) + (
            m.quantity if m.movement_type in incoming else -m.quantity)
        rows.append((m, balances[key], patients.get(numbers.get(m.reference))))
    return render(request, "core/register.html", {"membership": membership, "rows": rows[::-1]})
