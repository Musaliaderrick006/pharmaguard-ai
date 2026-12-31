import csv
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .models import (Expense, FacilityMembership as FM, Sale, SaleItem,
                     StockBatch, StockMovement, SupplierInvoice)
from .models import SaleReturn, SupplierReturn
from .dashboards import export
from .views import get_user_facility_membership

EDITORS = {FM.Role.FACILITY_ADMIN, FM.Role.MANAGER, FM.Role.ACCOUNTANT}
VIEWERS = EDITORS | {FM.Role.AUDITOR}
ZERO = Decimal("0.00")


def money(value):
    return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class ExpenseForm(forms.ModelForm):
    amount = forms.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01"))

    class Meta:
        model = Expense
        fields = ["date", "category", "description", "amount"]
        widgets = {"date": forms.DateInput(attrs={"type": "date"})}


def period(request):
    today = timezone.localdate()
    try:
        start = date.fromisoformat(request.GET.get("start") or str(today.replace(day=1)))
        end = date.fromisoformat(request.GET.get("end") or str(today))
    except ValueError:
        start, end = today.replace(day=1), today
    return (start, end) if start <= end else (end, start)


def build_report(facility, start, end):
    sales = Sale.objects.filter(facility=facility, created_at__date__range=(start, end))
    items = SaleItem.objects.filter(sale__in=sales).select_related("batch__medicine")
    revenue, cogs, by_medicine = ZERO, ZERO, {}
    for item in items:
        cost = money(item.quantity * item.batch.cost_price)
        revenue += item.line_total
        cogs += cost
        row = by_medicine.setdefault(item.batch.medicine_id, {
            "name": str(item.batch.medicine), "quantity": 0, "revenue": ZERO, "profit": ZERO})
        row["quantity"] += item.quantity
        row["revenue"] += item.line_total
        row["profit"] += item.line_total - cost
    losses = ZERO
    signs = {"disposal": 1, "adjustment_out": 1, "adjustment_in": -1}
    for move in StockMovement.objects.filter(
            facility=facility, movement_type__in=signs, created_at__date__range=(start, end)):
        losses += signs[move.movement_type] * money(move.quantity * move.unit_cost)
    expenses = sum((e.amount for e in Expense.objects.filter(
        facility=facility, voided=False, date__range=(start, end))), ZERO)
    methods = {label: ZERO for _, label in Sale.Payment.choices}
    daily = {}
    for sale in sales:
        methods[sale.get_payment_method_display()] += sale.total
        day = timezone.localtime(sale.created_at).date()
        daily[day] = daily.get(day, ZERO) + sale.total
    for back in SaleReturn.objects.filter(
            item__sale__facility=facility, created_at__date__range=(start, end)
    ).select_related("item__batch"):
        cost = money(back.quantity * back.item.batch.cost_price) if back.restocked else ZERO
        revenue -= back.refund
        cogs -= cost
        row = by_medicine.get(back.item.batch.medicine_id)
        if row:
            row["quantity"] -= back.quantity
            row["revenue"] -= back.refund
            row["profit"] -= back.refund - cost
    for sent in SupplierReturn.objects.filter(
            batch__facility=facility, created_at__date__range=(start, end)).select_related("batch"):
        losses += money(sent.quantity * sent.batch.cost_price) - sent.credit
    gross = revenue - cogs
    net = gross - losses - expenses
    percent = lambda value: round(value / revenue * 100, 1) if revenue else 0
    stock_value = sum((money(b.quantity_remaining * b.cost_price) for b in StockBatch.objects.filter(
        facility=facility, quantity_remaining__gt=0, expiry_date__gte=timezone.localdate(),
        status=StockBatch.Status.ACTIVE)), ZERO)
    owed = sum((i.balance for i in SupplierInvoice.objects.filter(order__facility=facility)), ZERO)
    return {
        "summary": [
            ("Sales revenue", revenue), ("Cost of goods sold", cogs), ("Gross profit", gross),
            ("Stock losses (write-offs and count differences)", losses),
            ("Operating expenses", expenses), ("Net profit", net)],
        "gross_margin": percent(gross), "net_margin": percent(net),
        "methods": methods.items(), "daily": sorted(daily.items()),
        "medicines": sorted(by_medicine.values(), key=lambda r: r["revenue"], reverse=True),
        "stock_value": stock_value, "owed": owed,
    }


def safe(text):
    """Stop spreadsheet programs treating text as a formula."""
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


@login_required
def reports(request):
    membership = get_user_facility_membership(request.user)
    if not membership or membership.role not in VIEWERS:
        return HttpResponseForbidden("You cannot view financial reports.")
    start, end = period(request)
    report = build_report(membership.facility, start, end)
    if request.GET.get("export") in ("xlsx", "pdf"):
        return export(request.GET["export"], membership.facility, start, end, report)
    if request.GET.get("export") == "csv":
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = f'attachment; filename="report_{start}_{end}.csv"'
        writer = csv.writer(response)
        writer.writerow(["From", start, "To", end])
        writer.writerows(report["summary"])
        writer.writerow([])
        writer.writerow(["Medicine", "Quantity", "Revenue", "Gross profit"])
        for r in report["medicines"]:
            writer.writerow([safe(r["name"]), r["quantity"], r["revenue"], r["profit"]])
        return response
    return render(request, "core/reports.html", {
        "membership": membership, "start": start, "end": end, **report})


@login_required
def expenses(request):
    membership = get_user_facility_membership(request.user)
    if not membership or membership.role not in VIEWERS:
        return HttpResponseForbidden("You cannot view expenses.")
    can_edit = membership.role in EDITORS
    form = ExpenseForm(request.POST or None, initial={"date": timezone.localdate()})
    if request.method == "POST":
        if not can_edit:
            return HttpResponseForbidden("You cannot record expenses.")
        if form.is_valid():
            form.instance.facility = membership.facility
            form.instance.recorded_by = request.user
            form.save()
            messages.success(request, "Expense recorded.")
            return redirect("core:expenses")
    return render(request, "core/expenses.html", {
        "membership": membership, "form": form, "can_edit": can_edit,
        "expenses": Expense.objects.filter(facility=membership.facility)[:200]})


@login_required
@require_POST
def void_expense(request, pk):
    membership = get_user_facility_membership(request.user)
    if not membership or membership.role not in EDITORS:
        return HttpResponseForbidden("You cannot void expenses.")
    expense = get_object_or_404(Expense, pk=pk, facility=membership.facility)
    expense.voided = True
    expense.save(update_fields=["voided"])
    return redirect("core:expenses")
