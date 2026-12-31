import uuid
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from .models import (FacilityMembership as FM, Medicine, PurchaseOrder,
                     PurchaseOrderItem, Supplier, SupplierInvoice, SupplierPayment)
from .services import RECEIVE_ROLES, receive_stock
from .views import get_user_facility_membership

MANAGERS = {FM.Role.FACILITY_ADMIN, FM.Role.MANAGER}
FINANCE = MANAGERS | {FM.Role.ACCOUNTANT}
BUYERS = RECEIVE_ROLES
Status = PurchaseOrder.Status
positive = {"max_digits": 12, "decimal_places": 3, "min_value": Decimal("0.001")}
price = {"max_digits": 14, "decimal_places": 2, "min_value": Decimal("0")}


class LineForm(forms.Form):
    medicine = forms.ModelChoiceField(queryset=Medicine.objects.none())
    quantity = forms.DecimalField(**positive)
    unit_price = forms.DecimalField(**price)


class ReceiveForm(forms.Form):
    batch_number = forms.CharField(max_length=100)
    expiry_date = forms.DateField()
    quantity = forms.DecimalField(**positive)
    selling_price = forms.DecimalField(**price)


class InvoiceForm(forms.Form):
    number = forms.CharField(max_length=60)
    amount = forms.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01"))


class PaymentForm(forms.Form):
    amount = forms.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01"))
    reference = forms.CharField(max_length=60)


def line_formset(organization, data=None):
    class Line(LineForm):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.fields["medicine"].queryset = Medicine.objects.filter(
                organization=organization, is_active=True)
            for field in self.fields.values():
                field.widget.attrs["class"] = "form-control"
    return forms.formset_factory(Line, extra=8)(data)


def require(membership, roles):
    if membership.role not in roles:
        raise PermissionDenied("Your role cannot do this.")


def valid(form):
    if not form.is_valid():
        raise ValidationError([f"{k}: {' '.join(v)}" for k, v in form.errors.items()])
    return form.cleaned_data


@login_required
def order_list(request):
    membership = get_user_facility_membership(request.user)
    if not membership or membership.role not in BUYERS | FINANCE:
        return HttpResponseForbidden("You cannot view purchasing.")
    facility = membership.facility
    suppliers = Supplier.objects.filter(organization=facility.organization, is_active=True)
    lines = line_formset(facility.organization, request.POST or None)
    error = ""
    if request.method == "POST":
        if membership.role not in BUYERS:
            return HttpResponseForbidden("You cannot create orders.")
        try:
            supplier = suppliers.filter(pk=uuid.UUID(request.POST.get("supplier", ""))).first()
            chosen = [f.cleaned_data for f in lines if f.cleaned_data] if lines.is_valid() else None
            if not supplier or not chosen:
                raise ValidationError("Choose a supplier and complete each line you use.")
            with transaction.atomic():
                order = PurchaseOrder.objects.create(
                    facility=facility, supplier=supplier, created_by=request.user,
                    number=f"PO{timezone.localdate():%y%m%d}-{uuid.uuid4().hex[:6].upper()}")
                for data in chosen:
                    PurchaseOrderItem.objects.create(order=order, **data)
            return redirect("core:order_detail", pk=order.pk)
        except (ValidationError, ValueError):
            error = "Choose a supplier and complete each line you use."
    return render(request, "core/orders.html", {
        "membership": membership, "suppliers": suppliers, "lines": lines, "error": error,
        "orders": PurchaseOrder.objects.filter(facility=facility).select_related("supplier")[:100]})


@transaction.atomic
def act(request, membership, order):
    data = request.POST
    action = data.get("action")
    order = PurchaseOrder.objects.select_for_update().get(pk=order.pk)
    if action == "approve" and order.status == Status.DRAFT:
        require(membership, MANAGERS)
        order.status, order.approved_by = Status.APPROVED, request.user
        order.save()
    elif action == "cancel" and order.status in (Status.DRAFT, Status.APPROVED):
        require(membership, MANAGERS)
        order.status = Status.CANCELLED
        order.save()
    elif action == "receive" and order.status == Status.APPROVED:
        item = order.items.get(pk=int(data.get("item")))
        cleaned = valid(ReceiveForm(data))
        if cleaned["quantity"] > item.outstanding:
            raise ValidationError(f"Only {item.outstanding} is still outstanding.")
        receive_stock(user=request.user, facility=order.facility, medicine=item.medicine,
                      supplier=order.supplier, cost_price=item.unit_price,
                      reference=order.number, **cleaned)
        item.received += cleaned["quantity"]
        item.save()
        if all(i.outstanding == 0 for i in order.items.all()):
            order.status = Status.RECEIVED
            order.save()
    elif action == "invoice" and order.status != Status.CANCELLED:
        require(membership, FINANCE)
        cleaned = valid(InvoiceForm(data))
        if SupplierInvoice.objects.filter(order__supplier=order.supplier,
                                          order__facility=order.facility,
                                          number__iexact=cleaned["number"]).exists():
            raise ValidationError("This supplier invoice is already recorded.")
        SupplierInvoice.objects.create(order=order, **cleaned)
    elif action == "pay":
        require(membership, FINANCE)
        invoice = order.invoices.select_for_update().get(pk=int(data.get("invoice")))
        cleaned = valid(PaymentForm(data))
        if cleaned["amount"] > invoice.balance:
            raise ValidationError(f"The balance is only {invoice.balance}.")
        SupplierPayment.objects.create(invoice=invoice, recorded_by=request.user, **cleaned)
        invoice.paid += cleaned["amount"]
        invoice.save()
    else:
        raise ValidationError("That action is not available for this order.")


@login_required
def order_detail(request, pk):
    membership = get_user_facility_membership(request.user)
    if not membership or membership.role not in BUYERS | FINANCE:
        return HttpResponseForbidden("You cannot view purchasing.")
    order = get_object_or_404(PurchaseOrder, pk=pk, facility=membership.facility)
    if request.method == "POST":
        try:
            act(request, membership, order)
            messages.success(request, "Saved.")
        except (ValidationError, PermissionDenied) as exc:
            messages.error(request, " ".join(getattr(exc, "messages", [str(exc)])))
        except (ValueError, TypeError, PurchaseOrderItem.DoesNotExist, SupplierInvoice.DoesNotExist):
            messages.error(request, "That entry could not be found.")
        return redirect("core:order_detail", pk=order.pk)
    items = order.items.select_related("medicine")
    invoices = order.invoices.all()
    return render(request, "core/order_detail.html", {
        "membership": membership, "order": order, "items": items, "invoices": invoices,
        "ordered": sum(i.quantity * i.unit_price for i in items),
        "delivered": sum(i.received * i.unit_price for i in items),
        "invoiced": sum(i.amount for i in invoices),
        "is_manager": membership.role in MANAGERS, "is_finance": membership.role in FINANCE,
        "can_receive": membership.role in BUYERS})
