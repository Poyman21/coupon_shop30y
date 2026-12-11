from django.contrib import admin
from django.urls import include, path

from shop import views as v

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

    # staff + admin console (login, /console/, /staff/, /settlement/)
    path("", include("console.urls")),
    path("admin/", admin.site.urls),
]
