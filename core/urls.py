
from django.urls import path

from . import views, views_stock

app_name = "core"

urlpatterns = [
    path(
        "inventory/",
        views.inventory_dashboard,
        name="inventory_dashboard",
    ),

    path(
        "inventory/batches/",
        views.stock_inventory,
        name="stock_inventory",
    ),

    path(
        "medicines/",
        views.medicine_list,
        name="medicine_list",
    ),

    path(
        "medicines/add/",
        views.medicine_create,
        name="medicine_create",
    ),

    path(
        "medicines/<uuid:pk>/edit/",
        views.medicine_update,
        name="medicine_update",
    ),

    path(
        "medicines/<uuid:pk>/toggle-status/",
        views.medicine_toggle_status,
        name="medicine_toggle_status",
    ),

    path(
        "suppliers/",
        views.supplier_list,
        name="supplier_list",
    ),

    path(
        "suppliers/add/",
        views.supplier_create,
        name="supplier_create",
    ),

    path(
        "suppliers/<uuid:pk>/edit/",
        views.supplier_update,
        name="supplier_update",
    ),

    path(
        "suppliers/<uuid:pk>/toggle-status/",
        views.supplier_toggle_status,
        name="supplier_toggle_status",
    ),

    path(
        "stock/receive/",
        views.stock_receive,
        name="stock_receive",
    ),
]

urlpatterns += [
    path("stock/movements/", views_stock.movement_list, name="movement_list"),
    path("stock/reorder-levels/", views_stock.reorder_levels, name="reorder_levels"),
]

from . import stock_control

urlpatterns += [
    path("stock/count/", stock_control.stock_count, name="stock_count"),
    path("stock/expiry/", stock_control.expiry_management, name="expiry_management"),
]

from . import sales

urlpatterns += [
    path("sales/", sales.sales_list, name="sales_list"),
    path("sales/new/", sales.sell, name="sell"),
    path("sales/<uuid:pk>/", sales.receipt, name="receipt"),
]

from . import procurement

urlpatterns += [
    path("purchasing/", procurement.order_list, name="order_list"),
    path("purchasing/<uuid:pk>/", procurement.order_detail, name="order_detail"),
]

from . import clinical

urlpatterns += [
    path("patients/", clinical.patient_list, name="patient_list"),
    path("patients/<uuid:pk>/", clinical.patient_detail, name="patient_detail"),
    path("prescriptions/<uuid:pk>/", clinical.prescription_detail, name="prescription_detail"),
]

from . import finance

urlpatterns += [
    path("finance/reports/", finance.reports, name="reports"),
    path("finance/expenses/", finance.expenses, name="expenses"),
    path("finance/expenses/<int:pk>/void/", finance.void_expense, name="void_expense"),
]

from . import access

urlpatterns += [
    path("organization/staff/", access.staff, name="staff"),
    path("organization/facilities/", access.facilities, name="facilities"),
    path("organization/audit/", access.audit_log, name="audit_log"),
    path("organization/password/", access.change_password, name="change_password"),
    path("set-password/<uidb64>/<token>/", access.set_password, name="set_password"),
]

from . import transfers

urlpatterns += [
    path("stock/transfers/", transfers.transfers, name="transfers"),
    path("notifications/", transfers.notifications, name="notifications"),
    path("manifest.webmanifest", transfers.manifest, name="manifest"),
    path("sw.js", transfers.service_worker, name="service_worker"),
]

from . import returns

urlpatterns += [
    path("sales/<uuid:pk>/return/", returns.sale_return, name="sale_return"),
    path("stock/supplier-returns/", returns.supplier_returns, name="supplier_returns"),
]

from . import safety

urlpatterns += [
    path("stock/approvals/", safety.approvals, name="approvals"),
    path("stock/requests/", safety.transfer_requests, name="transfer_requests"),
    path("stock/controlled-register/", safety.controlled_register, name="controlled_register"),
]

from . import dashboards

urlpatterns += [path("my-dashboard/", dashboards.dashboard, name="my_dashboard")]

from . import catalogue

urlpatterns += [path("medicines/catalogue/", catalogue.catalogue, name="catalogue")]
