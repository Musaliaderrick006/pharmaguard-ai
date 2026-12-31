import uuid
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Sum
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import redirect, render
from django.templatetags.static import static
from django.utils import timezone

from .models import (Facility, FacilityMedicineSetting, Medicine, Prescription,
                     PurchaseOrder, StockBatch, StockMovement, StockTransfer)
from .services import RECEIVE_ROLES, _require_positive_quantity, _to_decimal, _check_facility_access
from .views import get_user_facility_membership

Type = StockMovement.MovementType


def move(batch, kind, quantity, user, reference):
    StockMovement.objects.create(
        facility=batch.facility, batch=batch, movement_type=kind, quantity=quantity,
        unit_cost=batch.cost_price, reference=reference, performed_by=user)


@transaction.atomic
def send(*, user, source, destination, batch_id, quantity):
    _check_facility_access(user, source, RECEIVE_ROLES)
    if destination.organization_id != source.organization_id or destination.pk == source.pk:
        raise ValidationError("Choose another facility in your organization.")
    batch = StockBatch.objects.select_for_update().get(pk=batch_id, facility=source)
    quantity = _require_positive_quantity(quantity)
    if batch.status != StockBatch.Status.ACTIVE or batch.expiry_date < timezone.localdate():
        raise ValidationError("Only active, unexpired stock can be transferred.")
    if quantity > batch.quantity_remaining:
        raise ValidationError("There is not enough stock in that batch.")
    batch.quantity_remaining -= quantity
    if not batch.quantity_remaining:
        batch.status = StockBatch.Status.EXHAUSTED
    batch.save()
    transfer = StockTransfer.objects.create(
        source_batch=batch, destination=destination, quantity=quantity, sent_by=user)
    move(batch, Type.TRANSFER_OUT, quantity, user, f"TR-{str(transfer.pk)[:8]}")
    return transfer


@transaction.atomic
def receive(*, user, facility, transfer_id, quantity, note=""):
    _check_facility_access(user, facility, RECEIVE_ROLES)
    transfer = StockTransfer.objects.select_for_update().get(pk=transfer_id, destination=facility)
    if transfer.received_quantity is not None:
        raise ValidationError("This transfer was already received.")
    quantity = _to_decimal(quantity, "quantity")
    if quantity < 0 or quantity > transfer.quantity:
        raise ValidationError(f"Enter between 0 and {transfer.quantity}.")
    if quantity < transfer.quantity and not note.strip():
        raise ValidationError("Explain the shortage in the note.")
    origin = transfer.source_batch
    if quantity:
        batch = StockBatch.objects.select_for_update().filter(
            facility=facility, medicine=origin.medicine, batch_number=origin.batch_number).first()
        if batch:
            if batch.expiry_date != origin.expiry_date:
                raise ValidationError("A batch here has the same number but another expiry date.")
            batch.quantity_received += quantity
            batch.quantity_remaining += quantity
            if batch.status == StockBatch.Status.EXHAUSTED:
                batch.status = StockBatch.Status.ACTIVE
            batch.save()
        else:
            # Stock quarantined or recalled while in transit stays blocked.
            blocked = origin.status in (StockBatch.Status.QUARANTINED, StockBatch.Status.RECALLED)
            batch = StockBatch.objects.create(
                facility=facility, medicine=origin.medicine, supplier=origin.supplier,
                batch_number=origin.batch_number, expiry_date=origin.expiry_date,
                manufacture_date=origin.manufacture_date, quantity_received=quantity,
                quantity_remaining=quantity, cost_price=origin.cost_price,
                selling_price=origin.selling_price,
                status=origin.status if blocked else StockBatch.Status.ACTIVE)
        move(batch, Type.TRANSFER_IN, quantity, user, f"TR-{str(transfer.pk)[:8]}")
    transfer.received_quantity, transfer.received_by, transfer.note = quantity, user, note.strip()
    transfer.save()


@login_required
def transfers(request):
    membership = get_user_facility_membership(request.user)
    if not membership or membership.role not in RECEIVE_ROLES:
        return HttpResponseForbidden("You cannot transfer stock.")
    facility = membership.facility
    others = Facility.objects.filter(organization=facility.organization, is_active=True).exclude(pk=facility.pk)
    if request.method == "POST":
        data = request.POST
        try:
            if data.get("action") == "send":
                send(user=request.user, source=facility,
                     destination=others.get(pk=uuid.UUID(data.get("destination", ""))),
                     batch_id=uuid.UUID(data.get("batch", "")), quantity=data.get("quantity"))
            else:
                receive(user=request.user, facility=facility,
                        transfer_id=uuid.UUID(data.get("transfer", "")),
                        quantity=data.get("quantity"), note=data.get("note", ""))
            messages.success(request, "Transfer saved.")
        except (ValidationError, PermissionDenied) as exc:
            messages.error(request, " ".join(getattr(exc, "messages", [str(exc)])))
        except (ValueError, Facility.DoesNotExist, StockBatch.DoesNotExist, StockTransfer.DoesNotExist):
            messages.error(request, "Check the entries and try again.")
        return redirect("core:transfers")
    related = ("source_batch__medicine", "source_batch__facility", "destination")
    return render(request, "core/transfers.html", {
        "membership": membership, "others": others,
        "batches": StockBatch.objects.filter(
            facility=facility, status=StockBatch.Status.ACTIVE, quantity_remaining__gt=0,
            expiry_date__gte=timezone.localdate()).select_related("medicine"),
        "incoming": StockTransfer.objects.filter(destination=facility).select_related(*related)[:50],
        "outgoing": StockTransfer.objects.filter(source_batch__facility=facility).select_related(*related)[:50]})


def facility_alerts(facility):
    today = timezone.localdate()
    stock = StockBatch.objects.filter(facility=facility, quantity_remaining__gt=0)
    usable = dict(stock.filter(status=StockBatch.Status.ACTIVE, expiry_date__gte=today)
                  .values_list("medicine_id").annotate(t=Sum("quantity_remaining")).order_by())
    low = sum(1 for s in FacilityMedicineSetting.objects.filter(
        facility=facility, medicine__is_active=True) if usable.get(s.medicine_id, 0) <= s.reorder_level)
    alerts = [
        ("Medicines at or below reorder level", low, "core:reorder_levels"),
        ("Batches expiring within 30 days",
         stock.filter(expiry_date__range=(today, today + timedelta(days=30))).count(), "core:expiry_management"),
        ("Expired batches still on the shelf", stock.filter(expiry_date__lt=today).count(), "core:expiry_management"),
        ("Purchase orders awaiting approval", PurchaseOrder.objects.filter(
            facility=facility, status=PurchaseOrder.Status.DRAFT).count(), "core:order_list"),
        ("Prescriptions awaiting review", Prescription.objects.filter(
            patient__facility=facility, status=Prescription.Status.PENDING).count(), "core:patient_list"),
        ("Transfers to receive", StockTransfer.objects.filter(
            destination=facility, received_quantity__isnull=True).count(), "core:transfers"),
    ]
    return [a for a in alerts if a[1]]


@login_required
def notifications(request):
    membership = get_user_facility_membership(request.user)
    if not membership:
        return HttpResponseForbidden("No facility access.")
    return render(request, "core/notifications.html", {
        "membership": membership, "alerts": facility_alerts(membership.facility)})


def manifest(request):
    from django.http import JsonResponse
    return JsonResponse({
        "name": "PharmaGuard AI", "short_name": "PharmaGuard", "start_url": "/inventory/",
        "display": "standalone", "background_color": "#ffffff", "theme_color": "#0f766e",
        "icons": [{"src": static(f"icons/icon-{n}.png"), "sizes": f"{n}x{n}", "type": "image/png"}
                  for n in (192, 512)]}, content_type="application/manifest+json")


def service_worker(request):
    # Nothing is cached: pharmacy and patient data must always come from the server.
    script = """self.addEventListener('fetch', function (event) {
  if (event.request.mode !== 'navigate') return;
  event.respondWith(fetch(event.request).catch(function () {
    return new Response('<h1>You are offline</h1><p>Nothing was saved. Reconnect and try again.</p>',
      {headers: {'Content-Type': 'text/html'}});
  }));
});"""
    return HttpResponse(script, content_type="application/javascript")
