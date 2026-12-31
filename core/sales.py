import uuid
from decimal import ROUND_HALF_UP, Decimal

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from .models import FacilityMembership as FM, Medicine, Sale, SaleItem, StockBatch
from .services import DISPENSE_ROLES, _require_positive_quantity, _to_decimal, dispense_stock
from .views import get_user_facility_membership

DISCOUNT_ROLES = {FM.Role.FACILITY_ADMIN, FM.Role.MANAGER}
RX_ROLES = {FM.Role.FACILITY_ADMIN, FM.Role.MANAGER, FM.Role.PHARMACIST}


def money(value):
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def parse_discount(membership, value):
    percent = _to_decimal(value or "0", "discount")
    if percent < 0 or percent > 100:
        raise ValidationError("Discount must be between 0 and 100 percent.")
    if percent and membership.role not in DISCOUNT_ROLES:
        raise ValidationError("Only a manager can give a discount.")
    return percent


def quote(facility, medicine, quantity, discount=0):
    """Price a quantity from the batches FEFO would use."""
    total, left = Decimal("0"), quantity
    batches = StockBatch.objects.filter(
        facility=facility, medicine=medicine, status=StockBatch.Status.ACTIVE,
        quantity_remaining__gt=0, expiry_date__gte=timezone.localdate(),
    ).order_by("expiry_date", "received_at", "pk")
    for batch in batches:
        take = min(left, batch.quantity_remaining)
        total += money(take * batch.selling_price * (100 - discount) / 100)
        left -= take
        if not left:
            return total
    raise ValidationError(f"{medicine}: not enough usable stock.")


def check_rules(membership, lines, prescription_reference, controlled_ok=False):
    for medicine, _ in lines:
        if medicine.is_controlled and not controlled_ok:
            raise ValidationError(f"{medicine} is controlled and cannot be sold here yet.")
        if medicine.requires_prescription:
            if membership.role not in RX_ROLES:
                raise ValidationError(f"{medicine} needs a pharmacist or manager.")
            if not prescription_reference.strip():
                raise ValidationError(f"{medicine} needs a prescription reference.")


@transaction.atomic
def make_sale(*, user, membership, lines, token, expected_total, payment_method,
              amount_paid, payment_reference="", prescription_reference="", discount_percent="", controlled_ok=False):
    facility = membership.facility
    check_rules(membership, lines, prescription_reference, controlled_ok)
    percent = parse_discount(membership, discount_percent)
    if payment_method not in Sale.Payment.values:
        raise ValidationError("Choose a payment method.")
    if payment_method == Sale.Payment.MPESA and not payment_reference.strip():
        raise ValidationError("Enter the M-Pesa transaction code.")
    sale = Sale.objects.create(
        token=token, facility=facility, cashier=user,
        number=f"S{timezone.localdate():%y%m%d}-{uuid.uuid4().hex[:8].upper()}",
        payment_method=payment_method, payment_reference=payment_reference.strip(),
        prescription_reference=prescription_reference.strip(), total=0, amount_paid=0,
    )
    total = Decimal("0")
    for medicine, quantity in lines:
        for move in dispense_stock(user=user, facility=facility, medicine=medicine,
                                   quantity=quantity, reference=sale.number):
            full = money(move.quantity * move.batch.selling_price)
            line = money(move.quantity * move.batch.selling_price * (100 - percent) / 100)
            sale.discount += full - line
            SaleItem.objects.create(sale=sale, batch=move.batch, quantity=move.quantity,
                                    unit_price=move.batch.selling_price, line_total=line)
            total += line
    if total != expected_total:
        raise ValidationError("Prices or stock changed. Review the sale again.")
    paid = total
    if payment_method == Sale.Payment.CASH:
        paid = money(_require_positive_quantity(amount_paid or "0", "amount_paid")) if total else total
        if paid < total:
            raise ValidationError("Cash received is less than the total.")
    sale.total, sale.amount_paid = total, paid
    sale.save(update_fields=["total", "amount_paid", "discount"])
    return sale


@login_required
def sell(request):
    membership = get_user_facility_membership(request.user)
    if not membership or membership.role not in DISPENSE_ROLES:
        return HttpResponseForbidden("You cannot sell or dispense here.")
    medicines = Medicine.objects.filter(organization=membership.facility.organization, is_active=True)
    data = request.POST
    error, total = "", None
    picked = list(zip(data.getlist("medicine"), data.getlist("quantity")))
    code = data.get("scan", "").strip()
    if code:
        found = medicines.filter(barcode=code).first()
        if found:
            key = str(found.pk)
            for n, (pk, quantity) in enumerate(picked):
                if pk == key:
                    picked[n] = (pk, str((int(quantity) if quantity.isdigit() else 0) + 1))
                    break
            else:
                picked = [p for p in picked if p[0]]
                picked.append((key, "1"))
        else:
            error = "No medicine has that barcode."
    if request.method == "POST":
        token = data.get("token", "")
        try:
            token = uuid.UUID(token)
            done = Sale.objects.filter(token=token, facility=membership.facility).first()
            if done:
                return redirect("core:receipt", pk=done.pk)
            merged = {}
            for pk, quantity in picked:
                if pk:
                    medicine = medicines.get(pk=pk)
                    merged[medicine] = merged.get(medicine, 0) + _require_positive_quantity(quantity)
            lines = list(merged.items())
            if not lines:
                raise ValidationError("Add at least one medicine.")
            rx = data.get("prescription_reference", "")
            check_rules(membership, lines, rx)
            if "confirm" in data:
                sale = make_sale(
                    user=request.user, membership=membership, lines=lines, token=token,
                    expected_total=Decimal(data.get("expected_total", "0")),
                    payment_method=data.get("payment_method"),
                    amount_paid=data.get("amount_paid"),
                    payment_reference=data.get("payment_reference", ""),
                    prescription_reference=rx, discount_percent=data.get("discount"))
                return redirect("core:receipt", pk=sale.pk)
        except (ValidationError, PermissionDenied) as exc:
            error = " ".join(getattr(exc, "messages", [str(exc)]))
        except (Medicine.DoesNotExist, ValueError, ArithmeticError, IntegrityError):
            error = "The sale could not be completed. Check the entries and try again."
        try:
            percent = parse_discount(membership, data.get("discount"))
            total = sum(quote(membership.facility, m, q, percent) for m, q in lines)
        except (ValidationError, NameError) as exc:
            error = error or " ".join(getattr(exc, "messages", []))
    else:
        token = uuid.uuid4()
    rows = (picked + [("", "")] * 8)[:8]
    return render(request, "core/sell.html", {
        "membership": membership, "medicines": medicines, "rows": rows, "token": token,
        "error": error, "total": total, "data": data, "methods": Sale.Payment.choices})


@login_required
def receipt(request, pk):
    membership = get_user_facility_membership(request.user)
    if not membership:
        return HttpResponseForbidden("No facility access.")
    sale = get_object_or_404(Sale, pk=pk, facility=membership.facility)
    return render(request, "core/receipt.html", {
        "membership": membership, "sale": sale,
        "items": sale.items.select_related("batch__medicine")})


@login_required
def sales_list(request):
    membership = get_user_facility_membership(request.user)
    if not membership:
        return HttpResponseForbidden("No facility access.")
    sales = Sale.objects.filter(facility=membership.facility).select_related("cashier")
    return render(request, "core/sales.html", {
        "membership": membership,
        "page_obj": Paginator(sales, 25).get_page(request.GET.get("page"))})
