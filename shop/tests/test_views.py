import json

from django.contrib.auth import get_user_model
from django.test import TestCase

from shop.models import Redemption, Shop
from shop.services import access

from .helpers import make_coupon, make_shop, open_event, qr


class ShopAppTests(TestCase):
    def setUp(self):
        open_event()
        self.shop, self.code = make_shop()

    def test_link_login_then_scan(self):
        r = self.client.get(access.login_path(self.shop))
        self.assertRedirects(r, "/shop/", fetch_redirect_response=False)
        self.assertEqual(self.client.get("/shop/").status_code, 200)
        self.assertEqual(self.client.get("/shop/scan/").status_code, 200)
        c = make_coupon()
        r = self.client.post("/shop/api/scan", json.dumps({"content": qr(c), "ref": "r1"}), content_type="application/json")
        self.assertEqual((r.json()["result"], r.json()["count"]), ("OK", 1))
        self.assertEqual(self.client.get("/shop/history/").status_code, 200)

    def test_bad_or_old_link(self):
        old = access.login_path(self.shop)
        access.issue_code(self.shop)
        self.assertEqual(self.client.get(old).status_code, 403)
        self.assertEqual(self.client.get("/j/S001.1.WRONG").status_code, 403)

    def test_join_with_code_and_reissue_kicks_device(self):
        r = self.client.post("/shop/join/", {"s": "s001", "k": self.code.lower()})
        self.assertRedirects(r, "/shop/", fetch_redirect_response=False)
        access.issue_code(self.shop)
        self.assertRedirects(self.client.get("/shop/"), "/shop/join/?revoked=1", fetch_redirect_response=False)
        self.assertEqual(self.client.get("/shop/api/summary").status_code, 401)

    def test_wrong_code_and_no_cookie(self):
        r = self.client.post("/shop/join/", {"s": "S001", "k": "AAAA-AAAA"})
        self.assertContains(r, "ไม่ถูกต้อง")
        self.assertRedirects(self.client.get("/shop/"), "/shop/join/", fetch_redirect_response=False)

    def test_food_cookie_does_not_open_water_point(self):
        self.client.get(access.login_path(self.shop))
        self.assertEqual(self.client.get("/water-point/").status_code, 302)

    def test_water_point_flow(self):
        point, _ = make_shop("W01", Shop.WATER_POINT)
        self.client.get(access.login_path(point))
        self.assertEqual(self.client.get("/water-point/").status_code, 200)
        r = self.client.post("/water-point/api/scan", json.dumps({"content": qr(make_coupon("WATER"))}),
                             content_type="application/json")
        self.assertEqual(r.json()["result"], "OK")
        self.assertEqual(Redemption.objects.get().kind, Redemption.WATER)

    def test_public_pages(self):
        for url in ("/", "/shop/join/", "/water-point/join/", "/manifest.webmanifest", "/sw.js", "/login/"):
            self.assertEqual(self.client.get(url).status_code, 200, url)


class StaffTests(TestCase):
    def setUp(self):
        open_event()
        make_shop()
        U = get_user_model()
        self.staff = U.objects.create_user("st", password="x", is_staff=True)
        self.admin = U.objects.create_superuser("ad", password="x")

    def test_staff_pages_need_login(self):
        for url in ("/staff/", "/staff/water/", "/staff/api/food", "/staff/cards/", "/staff/import/"):
            self.assertEqual(self.client.get(url).status_code, 302, url)

    def test_device_cookie_is_not_staff(self):
        sh = Shop.objects.get()
        self.client.get(access.login_path(sh))
        self.assertEqual(self.client.get("/staff/api/food").status_code, 302)

    def test_staff_sees_dashboard_but_not_import(self):
        self.client.force_login(self.staff)
        for url in ("/staff/", "/staff/water/", "/staff/cards/"):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertEqual(self.client.get("/staff/api/food").json()["kpi"]["shops"], 1)
        self.assertEqual(self.client.get("/staff/import/").status_code, 302)
        self.assertEqual(self.client.post("/staff/cards/issue/").status_code, 302)

    def test_admin_import_and_issue(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get("/staff/import/").status_code, 200)
        r = self.client.post("/staff/cards/issue/", {"code": "S001"})
        self.assertRedirects(r, "/staff/cards/", fetch_redirect_response=False)
