from datetime import timedelta
from io import BytesIO

from django.contrib.auth.decorators import login_required
from django.db.models import Sum
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import render
from django.utils import timezone

from .models import FacilityMembership as FM, Sale, StockBatch
from .views import get_user_facility_membership


@login_required
def dashboard(request):
    from .clinical import CLINICAL
    from .finance import VIEWERS, build_report
    from .transfers import facility_alerts

    membership = get_user_facility_membership(request.user)
    if not membership:
        return HttpResponseForbidden("No facility access.")
    facility, role = membership.facility, membership.role
    today = timezone.localdate()
    mine = Sale.objects.filter(facility=facility, cashier=request.user, created_at__date=today)
    cards = [("My sales today (KSh)", mine.aggregate(t=Sum("total"))["t"] or 0)]
    bars = []
    if role in VIEWERS:
        month = build_report(facility, today.replace(day=1), today)
        cards += [(label + " this month (KSh)", value) for label, value in month["summary"]
                  if label in ("Sales revenue", "Gross profit", "Net profit")]
        cards += [("Stock value at cost (KSh)", month["stock_value"]),
                  ("Owed to suppliers (KSh)", month["owed"])]
        days = dict(build_report(facility, today - timedelta(days=13), today)["daily"])
        top = max(days.values(), default=0)
        for n in range(13, -1, -1):
            day = today - timedelta(days=n)
            value = days.get(day, 0)
            bars.append((day, value, int(value * 100 / top) if top else 0))
    alerts = [a for a in facility_alerts(facility)
              if a[2] != "core:patient_list" or role in CLINICAL]
    if role == FM.Role.CASHIER:
        alerts = []
    return render(request, "core/my_dashboard.html", {
        "membership": membership, "cards": cards, "bars": bars, "alerts": alerts})


def safe(value):
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@"):
        return "'" + value
    return value


def export(kind, facility, start, end, report):
    title = f"{facility.name}: {start} to {end}"
    summary = [["Measure", "KSh"]] + [[label, value] for label, value in report["summary"]]
    medicines = [["Medicine", "Quantity", "Revenue", "Gross profit"]] + [
        [r["name"], r["quantity"], r["revenue"], r["profit"]] for r in report["medicines"]]
    buffer = BytesIO()
    if kind == "xlsx":
        from openpyxl import Workbook

        book = Workbook()
        sheet = book.active
        sheet.title = "Profit and loss"
        stock = [["Medicine", "Batch", "Expiry", "Status", "Quantity", "Unit cost"]] + [
            [str(b.medicine), b.batch_number, b.expiry_date, b.get_status_display(),
             b.quantity_remaining, b.cost_price]
            for b in StockBatch.objects.filter(facility=facility, quantity_remaining__gt=0)
            .select_related("medicine")]
        for target, rows in ((sheet, [[title]] + summary),
                             (book.create_sheet("By medicine"), medicines),
                             (book.create_sheet("Stock now"), stock)):
            for row in rows:
                target.append([safe(cell) for cell in row])
            target.column_dimensions["A"].width = 42
            for letter in "BCDEF":
                target.column_dimensions[letter].width = 16
        book.save(buffer)
        content_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table
        from xml.sax.saxutils import escape

        styles = getSampleStyleSheet()
        story = [Paragraph(escape(title), styles["Title"])]
        for rows in (summary, medicines):
            text = [[str(c)[:45] for c in row] for row in rows]
            story += [Table(text, repeatRows=1, style=[("GRID", (0, 0), (-1, -1), 0.5, colors.grey)]),
                      Spacer(1, 16)]
        SimpleDocTemplate(buffer, pagesize=A4).build(story)
        content_type = "application/pdf"
    response = HttpResponse(buffer.getvalue(), content_type=content_type)
    response["Content-Disposition"] = f'attachment; filename="report_{start}_{end}.{kind}"'
    return response
