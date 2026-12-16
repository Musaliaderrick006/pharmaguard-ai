
from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password

from core.models import Facility


User = get_user_model()


class RegistrationForm(forms.ModelForm):
    """Registration form for a user and their first organization."""

    password1 = forms.CharField(
        label="Password",
        strip=False,
        widget=forms.PasswordInput(attrs={
            "placeholder": "Create a strong password",
            "autocomplete": "new-password",
        }),
    )

    password2 = forms.CharField(
        label="Confirm password",
        strip=False,
        widget=forms.PasswordInput(attrs={
            "placeholder": "Enter your password again",
            "autocomplete": "new-password",
        }),
    )

    organization_name = forms.CharField(
        label="Organization name",
        max_length=200,
        widget=forms.TextInput(attrs={
            "placeholder": "e.g. AfyaCare Group",
        }),
    )

    facility_name = forms.CharField(
        label="First facility name",
        max_length=200,
        widget=forms.TextInput(attrs={
            "placeholder": "e.g. AfyaCare Pharmacy",
        }),
    )

    facility_type = forms.ChoiceField(
        label="Facility type",
        choices=Facility.FacilityType.choices,
    )

    facility_phone = forms.CharField(
        label="Facility phone number",
        max_length=30,
        required=False,
        widget=forms.TextInput(attrs={
            "placeholder": "+254 7XX XXX XXX",
        }),
    )

    city = forms.CharField(
        label="City or town",
        max_length=100,
        required=False,
        widget=forms.TextInput(attrs={
            "placeholder": "e.g. Nairobi",
        }),
    )

    county = forms.CharField(
        label="County",
        max_length=100,
        required=False,
        widget=forms.TextInput(attrs={
            "placeholder": "e.g. Nairobi County",
        }),
    )

    class Meta:
        model = User
        fields = (
            "email",
            "display_name",
            "phone_number",
        )
        widgets = {
            "email": forms.EmailInput(attrs={
                "placeholder": "you@example.com",
                "autocomplete": "email",
            }),
            "display_name": forms.TextInput(attrs={
                "placeholder": "Your full name",
                "autocomplete": "name",
            }),
            "phone_number": forms.TextInput(attrs={
                "placeholder": "+254 7XX XXX XXX",
                "autocomplete": "tel",
            }),
        }

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()

        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError(
                "An account with this email address already exists."
            )

        return email

    def clean(self):
        cleaned_data = super().clean()

        password1 = cleaned_data.get("password1")
        password2 = cleaned_data.get("password2")

        if password1 and password2:
            if password1 != password2:
                self.add_error(
                    "password2",
                    "The passwords do not match.",
                )
            else:
                candidate_user = User(
                    email=cleaned_data.get("email", ""),
                    display_name=cleaned_data.get("display_name", ""),
                )

                try:
                    validate_password(password1, candidate_user)
                except forms.ValidationError as error:
                    self.add_error("password1", error)

        return cleaned_data

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data["password1"])

        if commit:
            user.save()

        return user
