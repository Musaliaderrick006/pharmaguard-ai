import csv
import io

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import redirect, render

from .dashboards import safe
from .models import Medicine
from .views import can_manage_medicine_catalogue, get_user_facility_membership

COLUMNS = ["generic_name", "brand_name", "strength", "dosage_form", "active_ingredient",
           "therapeutic_class", "unit_of_measure", "barcode", "requires_prescription", "is_controlled"]
FLAGS = {"requires_prescription", "is_controlled"}
KEY = ("generic_name", "brand_name", "strength", "dosage_form")


def cell(row, name):
    value = (row.get(name) or "").strip()
    if value[:1] == "'" and value[1:2] in ("=", "+", "-", "@"):
        value = value[1:]
    return value


@transaction.atomic
def import_medicines(organization, text):
    """Add every row or none. Returns (added, skipped as duplicates)."""
    reader = csv.DictReader(io.StringIO(text))
    missing = {"generic_name", "requires_prescription", "is_controlled"} - set(reader.fieldnames or [])
    if missing:
        raise ValidationError(f"Missing column(s): {', '.join(sorted(missing))}")
    existing = Medicine.objects.filter(organization=organization)
    seen = {tuple(v.lower() for v in row) for row in existing.values_list(*KEY)}
    barcodes = set(existing.exclude(barcode="").values_list("barcode", flat=True))
    added, skipped, problems = 0, 0, []
    for number, row in enumerate(reader, start=2):
        if number > 1001:
            raise ValidationError("Import at most 1000 medicines at a time.")
        data = {name: cell(row, name) for name in COLUMNS}
        data["dosage_form"] = data["dosage_form"].lower() or "other"
        data["unit_of_measure"] = data["unit_of_measure"] or "unit"
        for flag in FLAGS:
            answer = data[flag].lower()
            if answer not in ("yes", "no"):
                problems.append(f"Row {number}: {flag} must be yes or no.")
            data[flag] = answer == "yes"
        key = tuple(data[name].lower() for name in KEY)
        if key in seen:
            skipped += 1
            continue
        if data["barcode"] and data["barcode"] in barcodes:
            problems.append(f"Row {number}: barcode already used.")
        medicine = Medicine(organization=organization, **data)
        try:
            medicine.full_clean()
        except ValidationError as exc:
            problems.append(f"Row {number}: {'; '.join(exc.messages)}")
            continue
        if not problems:
            medicine.save()
        seen.add(key)
        barcodes.add(data["barcode"])
        added += 1
    if problems:
        raise ValidationError(problems[:10])
    return added, skipped


@login_required
def catalogue(request):
    membership = get_user_facility_membership(request.user)
    if not membership:
        return HttpResponseForbidden("No facility access.")
    organization = membership.facility.organization
    can_edit = can_manage_medicine_catalogue(membership)
    medicines = Medicine.objects.filter(organization=organization)
    export = request.GET.get("export")
    if export:
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="medicines.csv"'
        writer = csv.writer(response)
        writer.writerow(COLUMNS)
        if export != "template":
            for m in medicines:
                writer.writerow([("yes" if getattr(m, c) else "no") if c in FLAGS
                                 else safe(getattr(m, c)) for c in COLUMNS])
        return response
    if request.method == "POST":
        if not can_edit:
            return HttpResponseForbidden("You cannot change the catalogue.")
        upload = request.FILES.get("file")
        try:
            if not upload or upload.size > 1_000_000:
                raise ValidationError("Choose a CSV file smaller than 1 MB.")
            added, skipped = import_medicines(organization, upload.read().decode("utf-8-sig"))
            messages.success(request, f"{added} added, {skipped} already there.")
        except ValidationError as exc:
            messages.error(request, "Nothing imported. " + " ".join(exc.messages))
        except (UnicodeDecodeError, csv.Error):
            messages.error(request, "Save the file as CSV UTF-8 and try again.")
        return redirect("core:catalogue")
    categories = {}
    for medicine in medicines.order_by("therapeutic_class", "generic_name"):
        categories.setdefault(medicine.therapeutic_class.strip().title() or "Uncategorised", []).append(medicine)
    return render(request, "core/catalogue.html", {
        "membership": membership, "can_edit": can_edit, "categories": sorted(categories.items())})
