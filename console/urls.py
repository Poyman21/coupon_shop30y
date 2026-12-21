"""Console URLs: staff login, /console/* (Admin), /staff/* (dashboards, monitor, reports), /settlement/*.
Django's own admin stays at /admin/ (raw data editing)."""
from django.urls import path
from django.views.generic import RedirectView

from console import views_admin as a, views_auth as auth, views_map as mp, views_staff as st

urlpatterns = [
    path("login/", auth.login_view, name="login"),
    path("login/mfa/", auth.login_mfa),
    path("logout/", auth.logout_view),
    path("admin/login/", RedirectView.as_view(url="/login/", query_string=True)),  # MFA + throttle for /admin/ too

    # Admin
    path("console/", RedirectView.as_view(url="/console/food/")),
    path("console/food/", a.admin_food),
    path("console/food/void/", a.admin_food_void),
    path("console/coupon/restore/", a.admin_coupon_restore),
    path("console/coupon/clear-history/", a.admin_coupon_clear_history),
    path("console/water/", a.admin_water),
    path("console/batch-rules/", a.admin_batch_window),
    path("console/import/upload/", a.import_upload),
    path("console/import/<int:job_id>/", a.import_review),
    path("console/shops/", a.admin_shops),
    path("console/shops/cards.pdf", a.admin_cards),
    path("console/shops/links.csv", a.admin_links_csv),
    path("console/shops/rotate-all/", a.admin_rotate_all),
    path("console/shops/<str:code>/", a.admin_shop),
    path("console/map/", mp.admin_map),
    path("console/api/map", mp.admin_map_api),
    path("console/users/", a.admin_users),
    path("console/users/mfa/", a.admin_mfa),
    path("console/settings/", a.admin_settings),
    path("console/reset-scans/", a.admin_reset_scans),
    path("console/export/", a.admin_export),
    path("console/export/<str:what>.csv", a.admin_export_file),
    path("console/purge/", a.admin_purge),
    path("console/purge/report/<int:report_id>.<str:fmt>", a.admin_purge_report),
    path("console/test-scan/", a.admin_test_scan),
    path("console/api/test-scan", a.admin_test_scan_api),
    path("console/audit/", a.admin_audit),

    # Admin + Staff-WD
    path("settlement/", a.settlement),
    path("settlement/close/", a.settlement_close),
    path("settlement.csv", a.settlement_csv),
    path("settlement/scans.csv", a.scan_list_csv),

    # Admin + Staff-WD + Staff-CW (allocate / backfill check their own roles)
    path("staff/", st.dashboard_food),
    path("staff/water/", st.dashboard_water),
    path("staff/shops/", st.monitor_shops),
    path("staff/points/", st.monitor_points),
    path("staff/map/", mp.map_monitor),
    path("staff/map.jpg", mp.map_image),
    path("staff/api/map", mp.api_map),
    path("staff/shop/<str:code>/", st.shop_detail),
    path("staff/allocate/", st.allocate),
    path("staff/backfill/", st.backfill),
    path("staff/reports/", st.reports),
    path("staff/reports/report.<str:fmt>", st.report_file),
    path("staff/api/food", st.api_food),
    path("staff/api/water", st.api_water),
    path("staff/api/shop/<str:code>", st.api_shop),

    # old staff pages of the shop app
    path("staff/cards/", RedirectView.as_view(url="/console/shops/")),
    path("staff/import/", RedirectView.as_view(url="/console/food/")),
]
