
from django.contrib import messages
from django.contrib.auth import (
    login,
    logout,
)
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from core.models import (
    Organization,
    OrganizationMembership,
    Facility,
    FacilityMembership,
)

from .forms import RegistrationForm


def generate_facility_code(organization, facility_name):
    """Generate a unique facility code within an organization."""

    base = slugify(facility_name).upper()[:40] or "FACILITY"

    code = base
    counter = 2

    while Facility.objects.filter(
        organization=organization,
        code=code,
    ).exists():
        suffix = f"-{counter}"
        code = f"{base[:50 - len(suffix)]}{suffix}"
        counter += 1

    return code


def register_view(request):
    """Register a user and create their first organization and facility."""

    if request.user.is_authenticated:
        return redirect("dashboard")

    if request.method == "POST":
        form = RegistrationForm(request.POST)

        if form.is_valid():
            try:
                with transaction.atomic():
                    user = form.save()

                    organization = Organization.objects.create(
                        name=form.cleaned_data["organization_name"],
                        created_by=user,
                    )

                    OrganizationMembership.objects.create(
                        organization=organization,
                        user=user,
                        role=OrganizationMembership.Role.OWNER,
                        status=OrganizationMembership.Status.ACTIVE,
                        joined_at=timezone.now(),
                    )

                    facility_code = generate_facility_code(
                        organization,
                        form.cleaned_data["facility_name"],
                    )

                    facility = Facility.objects.create(
                        organization=organization,
                        name=form.cleaned_data["facility_name"],
                        code=facility_code,
                        facility_type=form.cleaned_data["facility_type"],
                        phone_number=form.cleaned_data["facility_phone"],
                        city=form.cleaned_data["city"],
                        county=form.cleaned_data["county"],
                    )

                    FacilityMembership.objects.create(
                        facility=facility,
                        user=user,
                        role=FacilityMembership.Role.FACILITY_ADMIN,
                        status=FacilityMembership.Status.ACTIVE,
                        joined_at=timezone.now(),
                    )

                login(request, user)

                messages.success(
                    request,
                    "Your PharmaGuard AI account and facility "
                    "have been created successfully.",
                )

                return redirect("dashboard")

            except IntegrityError:
                form.add_error(
                    None,
                    "Registration could not be completed because "
                    "of a database conflict. Please check your "
                    "details and try again.",
                )

    else:
        form = RegistrationForm()

    return render(
        request,
        "accounts/register.html",
        {"form": form},
    )


def login_view(request):
    """Authenticate users using their email address and password."""

    if request.user.is_authenticated:
        return redirect("dashboard")

    if request.method == "POST":
        form = AuthenticationForm(
            request,
            data=request.POST,
        )

        if form.is_valid():
            login(request, form.get_user())

            messages.success(
                request,
                "Welcome back to PharmaGuard AI.",
            )

            return redirect("dashboard")
    else:
        form = AuthenticationForm(request)

    return render(
        request,
        "accounts/login.html",
        {"form": form},
    )


@require_POST
def logout_view(request):
    """Log out the current user using a POST request."""

    logout(request)

    messages.success(
        request,
        "You have been logged out successfully.",
    )

    return redirect("login")


@login_required
def dashboard_view(request):
    """Display the user's first active and authorized facility."""

    active_membership = (
        FacilityMembership.objects.filter(
            user=request.user,
            status=FacilityMembership.Status.ACTIVE,
            facility__is_active=True,
            facility__organization__is_active=True,
            facility__organization__memberships__user=request.user,
            facility__organization__memberships__status=(
                OrganizationMembership.Status.ACTIVE
            ),
        )
        .select_related(
            "facility",
            "facility__organization",
        )
        .distinct()
        .first()
    )

    context = {
        "membership": active_membership,
        "facility": (
            active_membership.facility
            if active_membership
            else None
        ),
        "organization": (
            active_membership.facility.organization
            if active_membership
            else None
        ),
    }

    return render(
        request,
        "dashboard/index.html",
        context,
    )
def home_view(request):
    """Redirect visitors to the appropriate starting page."""
    if request.user.is_authenticated:
        return redirect("dashboard")
    return redirect("login")