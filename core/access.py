import uuid

from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.tokens import default_token_generator
from django.contrib.auth.views import PasswordChangeView, PasswordResetConfirmView
from django.core.paginator import Paginator
from django.db import transaction
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from .models import AuditLog, Facility, FacilityMembership as FM, OrganizationMembership as OM
from .views import get_user_facility_membership

User = get_user_model()
ORG_ADMINS = (OM.Role.OWNER, OM.Role.ADMIN)


def record(membership, user, action):
    AuditLog.objects.create(organization=membership.facility.organization,
                            facility=membership.facility, user=user, action=action[:255])


class AccessMiddleware:
    """Remember the chosen facility and record submitted changes."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            request.user._facility_id = request.session.get("facility_id")
        response = self.get_response(request)
        if request.method == "POST" and request.user.is_authenticated:
            membership = get_user_facility_membership(request.user)
            if membership:
                action = request.POST.get("action", "")
                record(membership, request.user,
                       f"POST {request.path} {action[:30]} (status {response.status_code})")
        return response


def org_role(membership):
    return OM.objects.filter(organization=membership.facility.organization,
                             user=membership.user, status=OM.Status.ACTIVE
                             ).values_list("role", flat=True).first()


class StaffForm(forms.Form):
    email = forms.EmailField()
    name = forms.CharField(max_length=150)
    role = forms.ChoiceField(choices=FM.Role.choices, initial=FM.Role.PHARMACIST)


class FacilityForm(forms.ModelForm):
    class Meta:
        model = Facility
        fields = ["name", "code", "facility_type", "city", "county"]


def only_this_org(user, organization):
    return not user.is_superuser and not OM.objects.filter(user=user).exclude(
        organization=organization).exists()


def password_link(request, user):
    return request.build_absolute_uri(reverse("core:set_password", args=[
        urlsafe_base64_encode(force_bytes(user.pk)), default_token_generator.make_token(user)]))


@login_required
def staff(request):
    membership = get_user_facility_membership(request.user)
    if not membership or org_role(membership) not in ORG_ADMINS:
        return HttpResponseForbidden("Only the owner or an administrator manages staff.")
    facility = membership.facility
    organization = facility.organization
    form, link, error = StaffForm(), "", ""
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "add":
            form = StaffForm(request.POST)
            if form.is_valid():
                email = form.cleaned_data["email"].strip().lower()
                user = User.objects.filter(email__iexact=email).first()
                if user and not OM.objects.filter(user=user, organization=organization).exists():
                    error = "That email already has an account elsewhere and cannot be added."
                elif user and FM.objects.filter(user=user, facility=facility).exists():
                    error = "That person is already on this facility's staff list."
                else:
                    with transaction.atomic():
                        if not user:
                            user = User(email=email, display_name=form.cleaned_data["name"])
                            user.set_unusable_password()
                            user.save()
                            OM.objects.create(organization=organization, user=user, role=OM.Role.MEMBER)
                            link = password_link(request, user)
                        FM.objects.create(facility=facility, user=user, role=form.cleaned_data["role"])
                    messages.success(request, f"{email} added.")
                    form = StaffForm()
        else:
            try:
                target = FM.objects.filter(pk=uuid.UUID(request.POST.get("member", "")), facility=facility).first()
            except ValueError:
                target = None
            protected = not target or target.user == request.user or OM.objects.filter(
                user=target.user, organization=organization, role=OM.Role.OWNER).exists()
            if protected:
                return HttpResponseForbidden("That account cannot be changed here.")
            if action == "role" and request.POST.get("role") in FM.Role.values:
                record(membership, request.user,
                       f"Role of {target.user.email}: {target.role} to {request.POST['role']}")
                target.role = request.POST["role"]
                target.save()
            elif action == "toggle":
                target.status = (FM.Status.SUSPENDED if target.status == FM.Status.ACTIVE
                                 else FM.Status.ACTIVE)
                target.save()
                record(membership, request.user, f"{target.user.email} is now {target.status}")
            elif action == "link" and only_this_org(target.user, organization):
                link = password_link(request, target.user)
                record(membership, request.user, f"Password link created for {target.user.email}")
    return render(request, "core/staff.html", {
        "membership": membership, "form": form, "link": link, "error": error,
        "roles": FM.Role.choices,
        "members": FM.objects.filter(facility=facility).select_related("user")})


@login_required
def facilities(request):
    membership = get_user_facility_membership(request.user)
    if not membership:
        return HttpResponseForbidden("You do not have access to a facility.")
    mine = FM.objects.filter(
        user=request.user, status=FM.Status.ACTIVE, facility__is_active=True,
        facility__organization__memberships__user=request.user,
        facility__organization__memberships__status=OM.Status.ACTIVE).select_related("facility")
    can_add = org_role(membership) in ORG_ADMINS
    form = FacilityForm()
    if request.method == "POST":
        if request.POST.get("action") == "switch":
            try:
                chosen = get_object_or_404(mine, facility_id=uuid.UUID(request.POST.get("facility", "")))
            except ValueError:
                return HttpResponseForbidden("Invalid facility.")
            request.session["facility_id"] = str(chosen.facility_id)
            return redirect("core:inventory_dashboard")
        if not can_add:
            return HttpResponseForbidden("Only the owner or an administrator adds facilities.")
        form = FacilityForm(request.POST)
        if form.is_valid():
            organization = membership.facility.organization
            if Facility.objects.filter(organization=organization, code__iexact=form.cleaned_data["code"]).exists():
                form.add_error("code", "This code is already used.")
            else:
                form.instance.organization = organization
                with transaction.atomic():
                    FM.objects.create(facility=form.save(), user=request.user, role=FM.Role.FACILITY_ADMIN)
                return redirect("core:facilities")
    return render(request, "core/facilities.html", {
        "membership": membership, "mine": mine, "form": form, "can_add": can_add})


@login_required
def audit_log(request):
    membership = get_user_facility_membership(request.user)
    if not membership or not (org_role(membership) in ORG_ADMINS or membership.role == FM.Role.AUDITOR):
        return HttpResponseForbidden("You cannot view the audit log.")
    entries = AuditLog.objects.filter(organization=membership.facility.organization)
    if org_role(membership) not in ORG_ADMINS:
        entries = entries.filter(facility=membership.facility)
    return render(request, "core/audit.html", {
        "membership": membership,
        "page_obj": Paginator(entries.select_related("user", "facility"), 50).get_page(request.GET.get("page"))})


set_password = PasswordResetConfirmView.as_view(
    template_name="core/password.html", success_url="/accounts/login/")
change_password = PasswordChangeView.as_view(
    template_name="core/password.html", success_url=reverse_lazy("core:facilities"))
