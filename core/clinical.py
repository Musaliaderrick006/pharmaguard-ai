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

from .models import (FacilityMembership as FM, Medicine, Patient, PatientAccessLog,
                     Prescription, PrescriptionItem, Sale)
from .sales import RX_ROLES, make_sale, quote
from .services import _require_positive_quantity
from .views import get_user_facility_membership

CLINICAL = RX_ROLES | {FM.Role.PHARMACY_TECHNICIAN, FM.Role.PRESCRIBER}
DISPENSERS = {FM.Role.PHARMACIST}
Status = Prescription.Status
date_input = forms.DateInput(attrs={"type": "date"})


class PatientForm(forms.ModelForm):
    class Meta:
        model = Patient
        fields = ["full_name", "date_of_birth", "phone_number", "allergies"]
        widgets = {"date_of_birth": date_input}


class PrescriptionForm(forms.ModelForm):
    class Meta:
        model = Prescription
        fields = ["prescriber_name", "prescriber_registration", "written_on", "valid_until"]
        widgets = {"written_on": date_input, "valid_until": date_input}

    def clean(self):
        data = super().clean()
        written, until = data.get("written_on"), data.get("valid_until")
        if written and until and (until < written or written > timezone.localdate()):
            raise forms.ValidationError("Check the prescription dates.")
        return data


class ItemForm(forms.ModelForm):
    class Meta:
        model = PrescriptionItem
        fields = ["medicine", "directions", "quantity"]

    def __init__(self, *args, organization=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["medicine"].queryset = Medicine.objects.filter(
            organization=organization, is_active=True)

    def clean_quantity(self):
        return _require_positive_quantity(self.cleaned_data["quantity"])


def allergy_matches(patient, medicine):
    """Simple word match on recorded allergies. Not a clinical interaction check."""
    text = f"{medicine.generic_name} {medicine.brand_name} {medicine.active_ingredient}".lower()
    words = patient.allergies.lower().replace(",", " ").split()
    return [w for w in words if len(w) > 3 and w not in ("none", "known") and w in text]


def member(request):
    membership = get_user_facility_membership(request.user)
    if not membership or membership.role not in CLINICAL:
        raise PermissionDenied("You cannot view patient records.")
    return membership


@login_required
def patient_list(request):
    membership = member(request)
    form = PatientForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.instance.facility = membership.facility
        return redirect("core:patient_detail", pk=form.save().pk)
    q = request.GET.get("q", "").strip()
    patients = Patient.objects.filter(facility=membership.facility)
    if q:
        patients = patients.filter(full_name__icontains=q)
    return render(request, "core/patients.html", {
        "membership": membership, "patients": patients[:100], "form": form, "q": q})


@login_required
def patient_detail(request, pk):
    membership = member(request)
    patient = get_object_or_404(Patient, pk=pk, facility=membership.facility)
    medicines = {"organization": membership.facility.organization}
    data = request.POST or None
    form = PrescriptionForm(data)
    item = ItemForm(data, **medicines)
    if data and form.is_valid() and item.is_valid():
        with transaction.atomic():
            form.instance.patient = patient
            form.instance.number = f"RX{timezone.localdate():%y%m%d}-{uuid.uuid4().hex[:6].upper()}"
            item.instance.prescription = form.save()
            item.save()
        return redirect("core:prescription_detail", pk=form.instance.pk)
    PatientAccessLog.objects.create(patient=patient, user=request.user)
    return render(request, "core/patient_detail.html", {
        "membership": membership, "patient": patient, "form": form, "item": item,
        "prescriptions": patient.prescriptions.all()})


@transaction.atomic
def dispense(request, membership, rx):
    data = request.POST
    rx = Prescription.objects.select_for_update().get(pk=rx.pk)
    token = uuid.UUID(data.get("token", ""))
    done = Sale.objects.filter(token=token, facility=membership.facility).first()
    if done:
        return done, None
    if rx.status != Status.APPROVED:
        raise ValidationError("Only an approved prescription can be dispensed.")
    if rx.valid_until < timezone.localdate():
        raise ValidationError("This prescription has expired.")
    chosen = []
    for item in rx.items.select_related("medicine"):
        raw = data.get(f"qty_{item.pk}", "").strip()
        if raw:
            quantity = _require_positive_quantity(raw)
            if quantity > item.outstanding:
                raise ValidationError(f"{item.medicine}: only {item.outstanding} outstanding.")
            chosen.append((item, quantity))
    if not chosen:
        raise ValidationError("Enter a quantity to dispense.")
    lines = {}
    for item, quantity in chosen:
        lines[item.medicine] = lines.get(item.medicine, 0) + quantity
    if not rx.prescriber_registration.strip() and any(m.is_controlled for m in lines):
        raise ValidationError("A controlled medicine needs the prescriber's registration number.")
    total = sum(quote(membership.facility, m, q) for m, q in lines.items())
    if "confirm" not in data:
        return None, total
    sale = make_sale(
        user=request.user, membership=membership, lines=list(lines.items()), token=token,
        expected_total=Decimal(data.get("expected_total", "0")),
        payment_method=data.get("payment_method"), amount_paid=data.get("amount_paid"),
        payment_reference=data.get("payment_reference", ""), prescription_reference=rx.number,
        controlled_ok=membership.role == FM.Role.PHARMACIST)
    for item, quantity in chosen:
        item.dispensed += quantity
        item.save()
    if all(i.outstanding <= 0 for i in rx.items.all()):
        rx.status = Status.COMPLETED
        rx.save()
    return sale, total


@login_required
def prescription_detail(request, pk):
    membership = member(request)
    rx = get_object_or_404(Prescription, pk=pk, patient__facility=membership.facility)
    can_review = membership.role in DISPENSERS
    add = ItemForm(organization=membership.facility.organization)
    total, error = None, ""
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "add" and rx.status == Status.PENDING:
                add = ItemForm(request.POST, organization=membership.facility.organization)
                if not add.is_valid():
                    raise ValidationError("Complete the medicine, directions and quantity.")
                add.instance.prescription = rx
                add.save()
                return redirect("core:prescription_detail", pk=rx.pk)
            if not can_review:
                raise PermissionDenied("A pharmacist must do this.")
            if action in ("approve", "reject") and rx.status == Status.PENDING:
                if action == "approve":
                    if not rx.patient.allergies.strip():
                        raise ValidationError("Record the patient's allergies (or 'None known') first.")
                    for item in rx.items.select_related("medicine"):
                        if allergy_matches(rx.patient, item.medicine):
                            raise ValidationError(f"{item.medicine} matches a recorded allergy.")
                rx.status = Status.APPROVED if action == "approve" else Status.REJECTED
                rx.reviewed_by = request.user
                rx.save()
                return redirect("core:prescription_detail", pk=rx.pk)
            sale, total = dispense(request, membership, rx)
            if sale:
                return redirect("core:receipt", pk=sale.pk)
        except (ValidationError, PermissionDenied) as exc:
            error = " ".join(getattr(exc, "messages", [str(exc)]))
        except (ValueError, ArithmeticError):
            error = "Check the entries and try again."
    PatientAccessLog.objects.create(patient=rx.patient, user=request.user)
    items = list(rx.items.select_related("medicine"))
    for item in items:
        item.entered = request.POST.get(f"qty_{item.pk}", "")
    return render(request, "core/prescription.html", {
        "membership": membership, "rx": rx, "items": items, "add": add, "can_review": can_review,
        "total": total, "error": error, "data": request.POST, "token": uuid.uuid4(),
        "methods": Sale.Payment.choices})
