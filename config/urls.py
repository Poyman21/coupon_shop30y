from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import path

from shop import views as v, views_staff as st

urlpatterns = [
    path("", v.landing),
    path("manifest.webmanifest", v.manifest),
    path("sw.js", v.service_worker),

    # login link from the card QR: opens straight into that shop's app
    path("j/<str:token>", v.link_login),
    path("j/<str:token>/", v.link_login),

    # food shop
    path("shop/join/", v.shop_join),
    path("shop/leave/", v.shop_leave),
    path("shop/", v.shop_home),
    path("shop/scan/", v.shop_scan),
    path("shop/history/", v.shop_history),
    path("shop/api/summary", v.shop_api_summary),
    path("shop/api/scan", v.shop_api_scan),
    path("shop/api/demo", v.shop_api_demo),

    # water point
    path("water-point/join/", v.point_join),
    path("water-point/leave/", v.point_leave),
    path("water-point/", v.point_home),
    path("water-point/scan/", v.point_scan),
    path("water-point/history/", v.point_history),
    path("water-point/api/summary", v.point_api_summary),
    path("water-point/api/scan", v.point_api_scan),
    path("water-point/api/demo", v.point_api_demo),

    # staff
    path("login/", auth_views.LoginView.as_view(template_name="shop/login.html", redirect_authenticated_user=True)),
    path("logout/", auth_views.LogoutView.as_view()),
    path("staff/", st.dashboard_food),
    path("staff/water/", st.dashboard_water),
    path("staff/api/food", st.api_food),
    path("staff/api/water", st.api_water),
    path("staff/cards/", st.cards),
    path("staff/cards/issue/", st.issue),
    path("staff/import/", st.import_csv),
    path("admin/", admin.site.urls),
]
