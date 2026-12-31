from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.forms import ModelForm
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.utils import timezone

from .models import FacilityMedicineSetting, Medicine, StockBatch, StockMovement
from .views import can_manage_suppliers, get_user_facility_membership


class ReorderForm(ModelForm):
    class Meta:
        model = FacilityMedicineSetting
        fields = ["reorder_level", "maximum_stock_level"]


@login_required
def movement_list(request):
    membership = get_user_facility_membership(request.user)
    if not membership:
        return HttpResponseForbidden("You do not have access to a pharmacy facility.")

    movements = StockMovement.objects.filter(
        facility=membership.facility
    ).select_related("batch__medicine", "performed_by")

    q = request.GET.get("q", "").strip()
    if q:
        movements = movements.filter(
            Q(batch__medicine__generic_name__icontains=q)
            | Q(batch__medicine__brand_name__icontains=q)
            | Q(batch__batch_number__icontains=q)
            | Q(reference__icontains=q)
        )

    kind = request.GET.get("type", "")
    if kind in StockMovement.MovementType.values:
        movements = movements.filter(movement_type=kind)

    params = request.GET.copy()
    params.pop("page", None)

    return render(request, "core/movement_list.html", {
        "membership": membership,
        "page_obj": Paginator(movements, 25).get_page(request.GET.get("page")),
        "q": q,
        "kind": kind,
        "types": StockMovement.MovementType.choices,
        "query": params.urlencode(),
    })


@login_required
def reorder_levels(request):
    membership = get_user_facility_membership(request.user)
    if not membership:
        return HttpResponseForbidden("You do not have access to a pharmacy facility.")

    facility = membership.facility
    medicines = Medicine.objects.filter(
        organization=facility.organization, is_active=True
    )
    can_edit = can_manage_suppliers(membership)

    if request.method == "POST":
        if not can_edit:
            return HttpResponseForbidden("You cannot change reorder levels.")
        try:
            medicine = medicines.get(pk=request.POST.get("medicine"))
        except (Medicine.DoesNotExist, ValidationError):
            return HttpResponseForbidden("Invalid medicine.")
        setting = FacilityMedicineSetting.objects.filter(
            facility=facility, medicine=medicine
        ).first() or FacilityMedicineSetting(facility=facility, medicine=medicine)
        form = ReorderForm(request.POST, instance=setting)
        if form.is_valid():
            form.save()
            messages.success(request, f"Saved levels for {medicine}.")
        else:
            errors = " ".join(e for errs in form.errors.values() for e in errs)
            messages.error(request, f"{medicine}: {errors}")
        return redirect("core:reorder_levels")

    settings = {
        s.medicine_id: s
        for s in FacilityMedicineSetting.objects.filter(facility=facility)
    }
    stock = dict(
        StockBatch.objects.filter(
            facility=facility,
            status=StockBatch.Status.ACTIVE,
            expiry_date__gte=timezone.localdate(),
        ).values_list("medicine_id").annotate(total=Sum("quantity_remaining")).order_by()
    )
    rows = [(m, stock.get(m.pk, 0), settings.get(m.pk)) for m in medicines]

    return render(request, "core/reorder_levels.html", {
        "membership": membership, "rows": rows, "can_edit": can_edit,
    })
