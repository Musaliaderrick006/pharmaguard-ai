
from django import forms

from .models import Medicine, StockBatch, Supplier


class MedicineForm(forms.ModelForm):
    """Form for creating and updating an organization's medicine catalogue."""

    class Meta:
        model = Medicine

        fields = [
            "generic_name",
            "brand_name",
            "strength",
            "dosage_form",
            "active_ingredient",
            "therapeutic_class",
            "unit_of_measure",
            "requires_prescription",
            "is_controlled",
            "is_high_alert",
            "requires_cold_chain",
            "barcode",
            "description",
        ]

        widgets = {
            "generic_name": forms.TextInput(attrs={
                "placeholder": "e.g. Paracetamol",
            }),
            "brand_name": forms.TextInput(attrs={
                "placeholder": "e.g. Panadol",
            }),
            "strength": forms.TextInput(attrs={
                "placeholder": "e.g. 500 mg",
            }),
            "active_ingredient": forms.TextInput(attrs={
                "placeholder": "e.g. Paracetamol",
            }),
            "therapeutic_class": forms.TextInput(attrs={
                "placeholder": "e.g. Analgesic",
            }),
            "unit_of_measure": forms.TextInput(attrs={
                "placeholder": "e.g. tablets, capsules, bottles",
            }),
            "barcode": forms.TextInput(attrs={
                "placeholder": "Enter barcode if available",
            }),
            "description": forms.Textarea(attrs={
                "rows": 4,
                "placeholder": "Additional medicine information...",
            }),
        }

    def __init__(self, *args, organization=None, **kwargs):
        self.organization = organization
        super().__init__(*args, **kwargs)

        for field in self.fields.values():
            field.widget.attrs["class"] = "form-control"

        for field_name in [
            "generic_name",
            "strength",
            "dosage_form",
            "unit_of_measure",
        ]:
            self.fields[field_name].required = True

        for field_name in [
            "requires_prescription",
            "is_controlled",
            "is_high_alert",
            "requires_cold_chain",
        ]:
            self.fields[field_name].required = False

    def clean_generic_name(self):
        value = self.cleaned_data["generic_name"]
        return " ".join(value.split()).strip()

    def clean_brand_name(self):
        value = self.cleaned_data.get("brand_name", "")
        return " ".join(value.split()).strip()

    def clean_strength(self):
        value = self.cleaned_data["strength"]
        return " ".join(value.split()).strip()

    def clean_barcode(self):
        barcode = self.cleaned_data.get("barcode", "").strip()

        if not barcode or not self.organization:
            return barcode

        existing = Medicine.objects.filter(
            organization=self.organization,
            barcode__iexact=barcode,
        )

        if self.instance.pk:
            existing = existing.exclude(pk=self.instance.pk)

        if existing.exists():
            raise forms.ValidationError(
                "This barcode is already registered in your organization."
            )

        return barcode

    def clean(self):
        cleaned_data = super().clean()

        generic_name = cleaned_data.get("generic_name")
        brand_name = cleaned_data.get("brand_name", "")
        strength = cleaned_data.get("strength")
        dosage_form = cleaned_data.get("dosage_form")

        if (
            self.organization
            and generic_name
            and strength
            and dosage_form
        ):
            existing = Medicine.objects.filter(
                organization=self.organization,
                generic_name__iexact=generic_name,
                brand_name__iexact=brand_name,
                strength__iexact=strength,
                dosage_form=dosage_form,
            )

            if self.instance.pk:
                existing = existing.exclude(pk=self.instance.pk)

            if existing.exists():
                self.add_error(
                    "generic_name",
                    "This medicine already exists with the same brand, "
                    "strength and dosage form in your organization.",
                )

        if (
            cleaned_data.get("is_controlled")
            and not cleaned_data.get("requires_prescription")
        ):
            self.add_error(
                "requires_prescription",
                "Controlled medicines must require a prescription.",
            )

        return cleaned_data


class SupplierForm(forms.ModelForm):
    """Form for managing an organization's supplier directory."""

    class Meta:
        model = Supplier

        fields = [
            "name",
            "contact_person",
            "phone_number",
            "email",
            "address",
            "city",
            "kra_pin",
            "notes",
        ]

        widgets = {
            "name": forms.TextInput(attrs={
                "placeholder": "e.g. Laborex Kenya Ltd",
            }),
            "contact_person": forms.TextInput(attrs={
                "placeholder": "Supplier representative",
            }),
            "phone_number": forms.TextInput(attrs={
                "placeholder": "e.g. 0712345678",
            }),
            "email": forms.EmailInput(attrs={
                "placeholder": "supplier@example.com",
            }),
            "address": forms.Textarea(attrs={
                "rows": 3,
                "placeholder": "Physical or postal address",
            }),
            "city": forms.TextInput(attrs={
                "placeholder": "e.g. Nairobi",
            }),
            "kra_pin": forms.TextInput(attrs={
                "placeholder": "Supplier KRA PIN",
            }),
            "notes": forms.Textarea(attrs={
                "rows": 4,
                "placeholder": "Additional supplier information...",
            }),
        }

    def __init__(self, *args, organization=None, **kwargs):
        self.organization = organization
        super().__init__(*args, **kwargs)

        for field in self.fields.values():
            field.widget.attrs["class"] = "form-control"

        self.fields["name"].required = True

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split()).strip()

        if self.organization:
            existing = Supplier.objects.filter(
                organization=self.organization,
                name__iexact=name,
            )

            if self.instance.pk:
                existing = existing.exclude(pk=self.instance.pk)

            if existing.exists():
                raise forms.ValidationError(
                    "A supplier with this name already exists "
                    "in your organization."
                )

        return name

    def clean_kra_pin(self):
        return self.cleaned_data.get("kra_pin", "").strip().upper()
class ReceiveStockForm(forms.Form):
    """Capture the details required to receive a medicine batch."""

    medicine = forms.ModelChoiceField(
        queryset=Medicine.objects.none(),
        empty_label="Select a medicine",
    )

    supplier = forms.ModelChoiceField(
        queryset=Supplier.objects.none(),
        required=False,
        empty_label="Select a supplier (optional)",
    )

    batch_number = forms.CharField(
        max_length=100,
        widget=forms.TextInput(attrs={
            "placeholder": "Supplier's batch or lot number",
        }),
    )

    manufacture_date = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )

    expiry_date = forms.DateField(
        widget=forms.DateInput(attrs={"type": "date"}),
    )

    quantity = forms.DecimalField(
        max_digits=12,
        decimal_places=3,
        min_value=0.001,
        widget=forms.NumberInput(attrs={
            "step": "0.001",
            "placeholder": "e.g. 100",
        }),
    )

    cost_price = forms.DecimalField(
        max_digits=14,
        decimal_places=2,
        min_value=0,
        widget=forms.NumberInput(attrs={
            "step": "0.01",
            "placeholder": "Cost per unit (KES)",
        }),
    )

    selling_price = forms.DecimalField(
        max_digits=14,
        decimal_places=2,
        min_value=0,
        widget=forms.NumberInput(attrs={
            "step": "0.01",
            "placeholder": "Selling price per unit (KES)",
        }),
    )

    reference = forms.CharField(
        max_length=100,
        required=False,
        widget=forms.TextInput(attrs={
            "placeholder": "Invoice or delivery note number",
        }),
    )

    storage_location = forms.CharField(
        max_length=100,
        required=False,
        widget=forms.TextInput(attrs={
            "placeholder": "e.g. Shelf A2, Fridge 1",
        }),
    )

    notes = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={
            "rows": 3,
            "placeholder": "Additional batch or delivery notes",
        }),
    )

    def __init__(self, *args, organization=None, facility=None, **kwargs):
        super().__init__(*args, **kwargs)

        self.organization = organization
        self.facility = facility

        self.fields["medicine"].queryset = Medicine.objects.none()
        self.fields["supplier"].queryset = Supplier.objects.none()

        if organization:
            self.fields["medicine"].queryset = (
                Medicine.objects.filter(
                    organization=organization,
                    is_active=True,
                ).order_by("generic_name", "strength")
            )

            self.fields["supplier"].queryset = (
                Supplier.objects.filter(
                    organization=organization,
                    is_active=True,
                ).order_by("name")
            )

        for field in self.fields.values():
            field.widget.attrs["class"] = "form-control"

    def clean_batch_number(self):
        batch_number = " ".join(
            self.cleaned_data["batch_number"].split()
        ).strip()

        medicine = self.cleaned_data.get("medicine")

        if self.facility and medicine and batch_number:
            duplicate = StockBatch.objects.filter(
                facility=self.facility,
                medicine=medicine,
                batch_number__iexact=batch_number,
            ).exists()

            if duplicate:
                raise forms.ValidationError(
                    "This batch number already exists for this medicine "
                    "at this facility."
                )

        return batch_number

    def clean(self):
        cleaned_data = super().clean()

        manufacture_date = cleaned_data.get("manufacture_date")
        expiry_date = cleaned_data.get("expiry_date")

        if (
            manufacture_date
            and expiry_date
            and manufacture_date > expiry_date
        ):
            self.add_error(
                "manufacture_date",
                "Manufacture date cannot be after the expiry date.",
            )

        if expiry_date:
            from django.utils import timezone

            if expiry_date < timezone.localdate():
                self.add_error(
                    "expiry_date",
                    "You cannot receive a batch that has already expired.",
                )

        return cleaned_data