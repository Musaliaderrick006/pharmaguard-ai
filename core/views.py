
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import F, Q, Sum
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .forms import MedicineForm, ReceiveStockForm, SupplierForm
from .models import (
    FacilityMembership,
    FacilityMedicineSetting,
    Medicine,
    OrganizationMembership,
    StockBatch,
    Supplier,
)
from .services import RECEIVE_ROLES, receive_stock
from decimal import Decimal

from django.core.paginator import Paginator
from django.db.models import (
    DecimalField,
    ExpressionWrapper,
    OuterRef,
    Subquery,
)


def get_user_facility_membership(user):
    """Return the user's first active, authorized facility membership."""

    memberships = (
        FacilityMembership.objects.filter(
            user=user,
            status=FacilityMembership.Status.ACTIVE,
            facility__is_active=True,
            facility__organization__is_active=True,
            facility__organization__memberships__user=user,
            facility__organization__memberships__status=(
                OrganizationMembership.Status.ACTIVE
            ),
        )
        .select_related("facility", "facility__organization")
        .distinct()
    )
    preferred = getattr(user, "_facility_id", None)
    chosen = memberships.filter(facility_id=preferred).first() if preferred else None
    return chosen or memberships.first()


def can_manage_medicine_catalogue(membership):
    """Check whether a facility member can manage the shared catalogue."""

    if not membership:
        return False

    organization_membership = OrganizationMembership.objects.filter(
        organization=membership.facility.organization,
        user=membership.user,
        status=OrganizationMembership.Status.ACTIVE,
    ).first()

    if not organization_membership:
        return False

    if organization_membership.role in [
        OrganizationMembership.Role.OWNER,
        OrganizationMembership.Role.ADMIN,
    ]:
        return True

    return membership.role in [
        FacilityMembership.Role.FACILITY_ADMIN,
        FacilityMembership.Role.MANAGER,
        FacilityMembership.Role.PHARMACIST,
    ]


def can_manage_suppliers(membership):
    """Check whether a facility member can manage the supplier directory."""

    if not membership:
        return False

    organization_membership = OrganizationMembership.objects.filter(
        organization=membership.facility.organization,
        user=membership.user,
        status=OrganizationMembership.Status.ACTIVE,
    ).first()

    if not organization_membership:
        return False

    if organization_membership.role in [
        OrganizationMembership.Role.OWNER,
        OrganizationMembership.Role.ADMIN,
    ]:
        return True

    return membership.role in [
        FacilityMembership.Role.FACILITY_ADMIN,
        FacilityMembership.Role.MANAGER,
        FacilityMembership.Role.PHARMACIST,
        FacilityMembership.Role.STOREKEEPER,
    ]


@login_required
def inventory_dashboard(request):
    """Display inventory intelligence for the user's authorized facility."""

    membership = get_user_facility_membership(request.user)

    if not membership:
        return render(
            request,
            "core/inventory_dashboard.html",
            {
                "membership": None,
                "facility": None,
                "organization": None,
                "total_medicines": 0,
                "total_stock_units": 0,
                "low_stock_count": 0,
                "expiring_count": 0,
                "expired_count": 0,
                "recent_batches": [],
                "low_stock_items": [],
            },
        )

    facility = membership.facility
    organization = facility.organization

    today = timezone.localdate()
    expiry_limit = today + timedelta(days=30)

    eligible_batches = StockBatch.objects.filter(
        facility=facility,
        status=StockBatch.Status.ACTIVE,
        quantity_remaining__gt=0,
        expiry_date__gte=today,
    )

    total_medicines = (
        eligible_batches.values("medicine_id").distinct().count()
    )

    total_stock_units = (
        eligible_batches.aggregate(
            total=Sum("quantity_remaining")
        )["total"] or 0
    )

    low_stock_queryset = (
        FacilityMedicineSetting.objects.filter(
            facility=facility,
            is_active=True,
            medicine__is_active=True,
        )
        .select_related("medicine")
        .annotate(
            current_stock=Sum(
                "medicine__stock_batches__quantity_remaining",
                filter=Q(
                    medicine__stock_batches__facility=facility,
                    medicine__stock_batches__status=(
                        StockBatch.Status.ACTIVE
                    ),
                    medicine__stock_batches__quantity_remaining__gt=0,
                    medicine__stock_batches__expiry_date__gte=today,
                ),
            )
        )
        .filter(
            Q(current_stock__isnull=True)
            | Q(current_stock__lte=F("reorder_level"))
        )
        .order_by("current_stock", "medicine__generic_name")
    )

    low_stock_count = low_stock_queryset.count()
    low_stock_items = low_stock_queryset[:8]

    expiring_count = StockBatch.objects.filter(
        facility=facility,
        status=StockBatch.Status.ACTIVE,
        quantity_remaining__gt=0,
        expiry_date__gte=today,
        expiry_date__lte=expiry_limit,
    ).count()

    expired_count = (
        StockBatch.objects.filter(
            facility=facility,
            quantity_remaining__gt=0,
            expiry_date__lt=today,
        )
        .exclude(
            status__in=[
                StockBatch.Status.EXHAUSTED,
                StockBatch.Status.RECALLED,
            ]
        )
        .count()
    )

    recent_batches = (
        StockBatch.objects.filter(facility=facility)
        .select_related("medicine", "supplier")
        .order_by("-received_at")[:6]
    )

    context = {
        "membership": membership,
        "facility": facility,
        "organization": organization,
        "total_medicines": total_medicines,
        "total_stock_units": total_stock_units,
        "low_stock_count": low_stock_count,
        "expiring_count": expiring_count,
        "expired_count": expired_count,
        "recent_batches": recent_batches,
        "low_stock_items": low_stock_items,
    }

    return render(request, "core/inventory_dashboard.html", context)


@login_required
def medicine_list(request):
    """Display the medicine catalogue for the user's organization."""

    membership = get_user_facility_membership(request.user)

    if not membership:
        return HttpResponseForbidden(
            "You do not have access to a pharmacy facility."
        )

    organization = membership.facility.organization

    medicines = Medicine.objects.filter(organization=organization)

    search_query = request.GET.get("q", "").strip()

    if search_query:
        medicines = medicines.filter(
            Q(generic_name__icontains=search_query)
            | Q(brand_name__icontains=search_query)
            | Q(strength__icontains=search_query)
            | Q(barcode__icontains=search_query)
            | Q(active_ingredient__icontains=search_query)
        )

    status_filter = request.GET.get("status", "active")

    if status_filter == "active":
        medicines = medicines.filter(is_active=True)
    elif status_filter == "inactive":
        medicines = medicines.filter(is_active=False)

    context = {
        "membership": membership,
        "organization": organization,
        "medicines": medicines,
        "search_query": search_query,
        "status_filter": status_filter,
        "can_manage_medicines": can_manage_medicine_catalogue(membership),
        "total_medicines": medicines.count(),
    }

    return render(request, "core/medicine_list.html", context)


@login_required
def medicine_create(request):
    """Register a medicine in the user's organization catalogue."""

    membership = get_user_facility_membership(request.user)

    if not membership:
        return HttpResponseForbidden(
            "You do not have access to a pharmacy facility."
        )

    if not can_manage_medicine_catalogue(membership):
        return HttpResponseForbidden(
            "You do not have permission to add medicines."
        )

    organization = membership.facility.organization

    if request.method == "POST":
        form = MedicineForm(request.POST, organization=organization)

        if form.is_valid():
            medicine = form.save(commit=False)
            medicine.organization = organization
            medicine.save()

            messages.success(
                request,
                f"{medicine} was added to the medicine catalogue.",
            )

            return redirect("core:medicine_list")
    else:
        form = MedicineForm(organization=organization)

    return render(
        request,
        "core/medicine_form.html",
        {
            "membership": membership,
            "form": form,
            "page_title": "Add medicine",
            "submit_label": "Save medicine",
        },
    )


@login_required
def medicine_update(request, pk):
    """Edit a medicine belonging to the user's organization."""

    membership = get_user_facility_membership(request.user)

    if not membership:
        return HttpResponseForbidden(
            "You do not have access to a pharmacy facility."
        )

    if not can_manage_medicine_catalogue(membership):
        return HttpResponseForbidden(
            "You do not have permission to edit medicines."
        )

    organization = membership.facility.organization

    medicine = get_object_or_404(
        Medicine,
        pk=pk,
        organization=organization,
    )

    if request.method == "POST":
        form = MedicineForm(
            request.POST,
            instance=medicine,
            organization=organization,
        )

        if form.is_valid():
            updated_medicine = form.save()

            messages.success(
                request,
                f"{updated_medicine} was updated successfully.",
            )

            return redirect("core:medicine_list")
    else:
        form = MedicineForm(
            instance=medicine,
            organization=organization,
        )

    return render(
        request,
        "core/medicine_form.html",
        {
            "membership": membership,
            "form": form,
            "medicine": medicine,
            "page_title": "Edit medicine",
            "submit_label": "Save changes",
        },
    )


@login_required
@require_POST
def medicine_toggle_status(request, pk):
    """Activate or deactivate a medicine without deleting its history."""

    membership = get_user_facility_membership(request.user)

    if not membership:
        return HttpResponseForbidden(
            "You do not have access to a pharmacy facility."
        )

    if not can_manage_medicine_catalogue(membership):
        return HttpResponseForbidden(
            "You do not have permission to change medicine status."
        )

    medicine = get_object_or_404(
        Medicine,
        pk=pk,
        organization=membership.facility.organization,
    )

    medicine.is_active = not medicine.is_active
    medicine.save(update_fields=["is_active", "updated_at"])

    if medicine.is_active:
        messages.success(request, f"{medicine} has been activated.")
    else:
        messages.success(request, f"{medicine} has been deactivated.")

    return redirect("core:medicine_list")


@login_required
def supplier_list(request):
    """Display the supplier directory for the user's organization."""

    membership = get_user_facility_membership(request.user)

    if not membership:
        return HttpResponseForbidden(
            "You do not have access to a pharmacy facility."
        )

    organization = membership.facility.organization

    suppliers = Supplier.objects.filter(
        organization=organization
    ).order_by("name")

    search_query = request.GET.get("q", "").strip()

    if search_query:
        suppliers = suppliers.filter(
            Q(name__icontains=search_query)
            | Q(contact_person__icontains=search_query)
            | Q(phone_number__icontains=search_query)
            | Q(email__icontains=search_query)
            | Q(city__icontains=search_query)
            | Q(kra_pin__icontains=search_query)
        )

    status_filter = request.GET.get("status", "active")

    if status_filter == "active":
        suppliers = suppliers.filter(is_active=True)
    elif status_filter == "inactive":
        suppliers = suppliers.filter(is_active=False)

    context = {
        "membership": membership,
        "organization": organization,
        "suppliers": suppliers,
        "search_query": search_query,
        "status_filter": status_filter,
        "can_manage_suppliers": can_manage_suppliers(membership),
        "total_suppliers": suppliers.count(),
    }

    return render(request, "core/supplier_list.html", context)


@login_required
def supplier_create(request):
    """Add a supplier to the user's organization."""

    membership = get_user_facility_membership(request.user)

    if not membership:
        return HttpResponseForbidden(
            "You do not have access to a pharmacy facility."
        )

    if not can_manage_suppliers(membership):
        return HttpResponseForbidden(
            "You do not have permission to add suppliers."
        )

    organization = membership.facility.organization

    if request.method == "POST":
        form = SupplierForm(request.POST, organization=organization)

        if form.is_valid():
            supplier = form.save(commit=False)
            supplier.organization = organization
            supplier.save()

            messages.success(
                request,
                f"{supplier.name} was added to your supplier directory.",
            )

            return redirect("core:supplier_list")
    else:
        form = SupplierForm(organization=organization)

    return render(
        request,
        "core/supplier_form.html",
        {
            "membership": membership,
            "form": form,
            "page_title": "Add supplier",
            "submit_label": "Save supplier",
        },
    )


@login_required
def supplier_update(request, pk):
    """Edit a supplier belonging to the user's organization."""

    membership = get_user_facility_membership(request.user)

    if not membership:
        return HttpResponseForbidden(
            "You do not have access to a pharmacy facility."
        )

    if not can_manage_suppliers(membership):
        return HttpResponseForbidden(
            "You do not have permission to edit suppliers."
        )

    organization = membership.facility.organization

    supplier = get_object_or_404(
        Supplier,
        pk=pk,
        organization=organization,
    )

    if request.method == "POST":
        form = SupplierForm(
            request.POST,
            instance=supplier,
            organization=organization,
        )

        if form.is_valid():
            updated_supplier = form.save()

            messages.success(
                request,
                f"{updated_supplier.name} was updated successfully.",
            )

            return redirect("core:supplier_list")
    else:
        form = SupplierForm(
            instance=supplier,
            organization=organization,
        )

    return render(
        request,
        "core/supplier_form.html",
        {
            "membership": membership,
            "form": form,
            "supplier": supplier,
            "page_title": "Edit supplier",
            "submit_label": "Save changes",
        },
    )


@login_required
@require_POST
def supplier_toggle_status(request, pk):
    """Activate or deactivate a supplier without deleting its history."""

    membership = get_user_facility_membership(request.user)

    if not membership:
        return HttpResponseForbidden(
            "You do not have access to a pharmacy facility."
        )

    if not can_manage_suppliers(membership):
        return HttpResponseForbidden(
            "You do not have permission to change supplier status."
        )

    supplier = get_object_or_404(
        Supplier,
        pk=pk,
        organization=membership.facility.organization,
    )

    supplier.is_active = not supplier.is_active
    supplier.save(update_fields=["is_active", "updated_at"])

    if supplier.is_active:
        messages.success(
            request,
            f"{supplier.name} has been activated.",
        )
    else:
        messages.success(
            request,
            f"{supplier.name} has been deactivated.",
        )

    return redirect("core:supplier_list")


@login_required
def stock_receive(request):
    """Receive a new medicine batch into the user's active facility."""

    membership = get_user_facility_membership(request.user)

    if not membership:
        return HttpResponseForbidden(
            "You do not have access to an active pharmacy facility."
        )

    if membership.role not in RECEIVE_ROLES:
        return HttpResponseForbidden(
            "You do not have permission to receive stock at this facility."
        )

    facility = membership.facility
    organization = facility.organization

    if request.method == "POST":
        form = ReceiveStockForm(
            request.POST,
            organization=organization,
            facility=facility,
        )

        if form.is_valid():
            data = form.cleaned_data

            try:
                with transaction.atomic():
                    batch = receive_stock(
                        user=request.user,
                        facility=facility,
                        medicine=data["medicine"],
                        supplier=data.get("supplier"),
                        batch_number=data["batch_number"],
                        manufacture_date=data.get("manufacture_date"),
                        expiry_date=data["expiry_date"],
                        quantity=data["quantity"],
                        cost_price=data["cost_price"],
                        selling_price=data["selling_price"],
                        reference=data.get("reference", ""),
                        notes=data.get("notes", ""),
                    )

                    storage_location = data.get(
                        "storage_location", ""
                    ).strip()

                    if storage_location:
                        setting, created = (
                            FacilityMedicineSetting.objects.get_or_create(
                                facility=facility,
                                medicine=batch.medicine,
                                defaults={
                                    "reorder_level": 0,
                                    "storage_location": storage_location,
                                },
                            )
                        )

                        if not created:
                            setting.storage_location = storage_location
                            setting.save(
                                update_fields=["storage_location"]
                            )

            except PermissionDenied as exc:
                return HttpResponseForbidden(str(exc))

            except ValidationError as exc:
                if hasattr(exc, "message_dict"):
                    for field, errors in exc.message_dict.items():
                        target_field = (
                            field if field in form.fields else None
                        )
                        for error in errors:
                            form.add_error(target_field, error)
                else:
                    for error in exc.messages:
                        form.add_error(None, error)

            else:
                messages.success(
                    request,
                    (
                        f"Successfully received {batch.quantity_received} "
                        f"units of {batch.medicine} "
                        f"(Batch: {batch.batch_number})."
                    ),
                )
                return redirect("core:stock_receive")

    else:
        form = ReceiveStockForm(
            organization=organization,
            facility=facility,
        )

    return render(
        request,
        "core/stock_receive_form.html",
        {
            "membership": membership,
            "facility": facility,
            "organization": organization,
            "form": form,
        },
    )
@login_required
def stock_inventory(request):
    """Display facility-specific stock batches and inventory intelligence."""

    membership = get_user_facility_membership(request.user)

    if not membership:
        return HttpResponseForbidden(
            "You do not have access to a pharmacy facility."
        )

    facility = membership.facility
    organization = facility.organization
    today = timezone.localdate()
    expiry_limit = today + timedelta(days=30)

    # Retrieve only batches belonging to this facility.
    batches = (
        StockBatch.objects.filter(facility=facility)
        .select_related("medicine", "supplier")
        .annotate(
            storage_location=Subquery(
                FacilityMedicineSetting.objects.filter(
                    facility=facility,
                    medicine_id=OuterRef("medicine_id"),
                    is_active=True,
                ).values("storage_location")[:1]
            )
        )
        .order_by("expiry_date", "medicine__generic_name", "batch_number")
    )

    # Search across medicine, batch, barcode and supplier details.
    search_query = request.GET.get("q", "").strip()

    if search_query:
        batches = batches.filter(
            Q(medicine__generic_name__icontains=search_query)
            | Q(medicine__brand_name__icontains=search_query)
            | Q(medicine__barcode__icontains=search_query)
            | Q(batch_number__icontains=search_query)
            | Q(supplier__name__icontains=search_query)
        )

    # Filter by the batch's recorded status.
    status_filter = request.GET.get("status", "")

    valid_statuses = {
        value for value, label in StockBatch.Status.choices
    }

    if status_filter in valid_statuses:
        batches = batches.filter(status=status_filter)
    else:
        status_filter = ""

    # Additional expiry filters.
    expiry_filter = request.GET.get("expiry", "")

    if expiry_filter == "expired":
        batches = batches.filter(
            expiry_date__lt=today,
            quantity_remaining__gt=0,
        ).exclude(
            status__in=[
                StockBatch.Status.EXHAUSTED,
                StockBatch.Status.RECALLED,
            ]
        )

    elif expiry_filter == "expiring":
        batches = batches.filter(
            status=StockBatch.Status.ACTIVE,
            quantity_remaining__gt=0,
            expiry_date__gte=today,
            expiry_date__lte=expiry_limit,
        )

    elif expiry_filter == "valid":
        batches = batches.filter(
            status=StockBatch.Status.ACTIVE,
            quantity_remaining__gt=0,
            expiry_date__gt=expiry_limit,
        )

    elif expiry_filter:
        expiry_filter = ""

    # Facility-wide summary figures, independent of the current filters.
    facility_batches = StockBatch.objects.filter(facility=facility)

    available_batches = facility_batches.filter(
        status=StockBatch.Status.ACTIVE,
        quantity_remaining__gt=0,
        expiry_date__gte=today,
    )

    total_batches = facility_batches.count()

    total_stock_units = (
        available_batches.aggregate(
            total=Sum("quantity_remaining")
        )["total"]
        or Decimal("0")
    )

    stock_value = (
        available_batches.aggregate(
            total=Sum(
                ExpressionWrapper(
                    F("quantity_remaining") * F("cost_price"),
                    output_field=DecimalField(
                        max_digits=14,
                        decimal_places=2,
                    ),
                )
            )
        )["total"]
        or Decimal("0.00")
    )

    expiring_count = facility_batches.filter(
        status=StockBatch.Status.ACTIVE,
        quantity_remaining__gt=0,
        expiry_date__gte=today,
        expiry_date__lte=expiry_limit,
    ).count()

    expired_count = (
        facility_batches.filter(
            quantity_remaining__gt=0,
            expiry_date__lt=today,
        )
        .exclude(
            status__in=[
                StockBatch.Status.EXHAUSTED,
                StockBatch.Status.RECALLED,
            ]
        )
        .count()
    )

    # Paginate the filtered inventory list.
    paginator = Paginator(batches, 20)
    page_number = request.GET.get("page")
    page_obj = paginator.get_page(page_number)

    # Preserve active filters when navigating between pages.
    query_params = request.GET.copy()
    query_params.pop("page", None)
    filter_query = query_params.urlencode()

    context = {
        "membership": membership,
        "facility": facility,
        "organization": organization,
        "page_obj": page_obj,
        "search_query": search_query,
        "status_filter": status_filter,
        "expiry_filter": expiry_filter,
        "status_choices": StockBatch.Status.choices,
        "filter_query": filter_query,
        "today": today,
        "expiry_limit": expiry_limit,
        "total_batches": total_batches,
        "total_stock_units": total_stock_units,
        "stock_value": stock_value,
        "expiring_count": expiring_count,
        "expired_count": expired_count,
    }

    return render(request, "core/stock_inventory.html", context)