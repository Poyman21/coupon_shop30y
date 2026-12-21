import io
import json

import pyotp
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase

from console.models import AuditLog, PurgeReport, SiteMap, StaffProfile
from shop.models import Coupon, EventSetting, Redemption, Shop
from shop.services import access
from shop.tests.helpers import make_coupon, make_shop, open_event, qr

ADMIN_PAGES = ["/console/food/", "/console/water/", "/console/shops/", "/console/shops/S001/", "/console/map/",
               "/console/users/", "/console/users/mfa/", "/console/settings/", "/console/export/", "/console/purge/",
               "/console/test-scan/", "/console/audit/"]
STAFF_PAGES = ["/staff/", "/staff/water/", "/staff/shops/", "/staff/points/", "/staff/map/", "/staff/shop/S001/",
               "/staff/reports/", "/staff/allocate/", "/staff/backfill/", "/settlement/"]
APIS = ["/staff/api/food", "/staff/api/water", "/staff/api/shop/S001", "/staff/api/map"]


def user(name, role):
    U = get_user_model()
    if role == "ADMIN":
        return U.objects.create_superuser(name, password="pw-123456")
    u = U.objects.create_user(name, password="pw-123456", is_staff=True)
    if role == "CW":
        StaffProfile.objects.create(user=u, role="CW")
    return u


class Base(TestCase):
    def setUp(self):
        cache.clear()
        open_event()
        self.shop, _ = make_shop()
        self.point, _ = make_shop("W01", Shop.WATER_POINT)
        self.admin, self.staff, self.cw = user("ad", "ADMIN"), user("st", "STAFF"), user("cw", "CW")


class PermissionTests(Base):
    def test_anonymous_and_shop_device_are_kept_out(self):
        for url in ADMIN_PAGES + STAFF_PAGES:
            self.assertEqual(self.client.get(url).status_code, 302, url)
        self.client.get(access.login_path(self.shop))  # a shop phone's cookie is not a staff login
        for url in APIS:
            self.assertEqual(self.client.get(url).status_code, 403, url)

    def test_admin_sees_everything(self):
        self.client.force_login(self.admin)
        for url in ADMIN_PAGES + STAFF_PAGES + APIS:
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_staff_wd(self):
        self.client.force_login(self.staff)
        for url in STAFF_PAGES + APIS:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        for url in ADMIN_PAGES:
            self.assertEqual(self.client.get(url).status_code, 403, url)
        self.assertEqual(self.client.get("/staff/allocate/?kind=WATER_POINT").status_code, 403)

    def test_staff_cw_monitors_only(self):
        self.client.force_login(self.cw)
        for url in ["/staff/", "/staff/water/", "/staff/shops/", "/staff/map/", "/staff/reports/"] + APIS:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        for url in ["/staff/allocate/", "/staff/backfill/", "/settlement/", "/settlement/scans.csv"] + ADMIN_PAGES:
            self.assertEqual(self.client.get(url).status_code, 403, url)

    def test_non_staff_user_cannot_log_in(self):
        get_user_model().objects.create_user("plain", password="pw-123456")
        r = self.client.post("/login/", {"username": "plain", "password": "pw-123456"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.client.get("/staff/").status_code, 302)

    def test_old_staff_pages_redirect(self):
        self.assertRedirects(self.client.get("/staff/cards/"), "/console/shops/", fetch_redirect_response=False)
        self.assertRedirects(self.client.get("/staff/import/"), "/console/food/", fetch_redirect_response=False)


class LoginTests(Base):
    def test_login_home_by_role_and_case_insensitive(self):
        r = self.client.post("/login/", {"username": "AD ", "password": "pw-123456"})
        self.assertRedirects(r, "/console/food/", fetch_redirect_response=False)
        self.client.post("/logout/")
        r = self.client.post("/login/", {"username": "st", "password": "pw-123456"})
        self.assertRedirects(r, "/staff/", fetch_redirect_response=False)
        self.assertTrue(AuditLog.objects.filter(action="LOGIN").exists())

    def test_throttle(self):
        for _ in range(5):
            self.client.post("/login/", {"username": "st", "password": "wrong"})
        self.client.post("/login/", {"username": "st", "password": "pw-123456"})
        self.assertEqual(self.client.get("/staff/").status_code, 302)  # locked even with the right password

    def test_mfa(self):
        secret = pyotp.random_base32()
        StaffProfile.objects.update_or_create(user=self.admin, defaults={"mfa_secret": secret})
        r = self.client.post("/login/", {"username": "ad", "password": "pw-123456"})
        self.assertRedirects(r, "/login/mfa/", fetch_redirect_response=False)
        self.assertEqual(self.client.get("/console/food/").status_code, 302)  # not logged in yet
        self.client.post("/login/mfa/", {"code": "000000"})
        self.client.post("/login/mfa/", {"code": pyotp.TOTP(secret).now()})
        self.assertEqual(self.client.get("/console/food/").status_code, 200)

    def test_django_admin_login_goes_through_console_login(self):
        r = self.client.get("/admin/login/?next=/admin/")
        self.assertRedirects(r, "/login/?next=/admin/", fetch_redirect_response=False)


class AdminActionTests(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)

    def test_users_create_role_toggle(self):
        self.client.post("/console/users/", {"action": "create", "username": "cw2", "role": "CW", "password": "pw-123456"})
        u = get_user_model().objects.get(username="cw2")
        self.assertEqual((u.is_staff, u.is_superuser, u.console.role), (True, False, "CW"))
        self.client.post("/console/users/", {"action": "role", "id": u.id, "role": "ADMIN"})
        u.refresh_from_db()
        self.assertTrue(u.is_superuser)
        self.client.post("/console/users/", {"action": "toggle", "id": self.admin.id})
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)  # cannot switch yourself off

    def test_add_shop_and_cards_pdf_and_links(self):
        r = self.client.post("/console/shops/", {"code": "s002", "name": "ร้านใหม่", "kind": "FOOD", "target_qty": "10"})
        self.assertRedirects(r, "/console/shops/S002/", fetch_redirect_response=False)
        self.assertTrue(access.is_issued(Shop.objects.get(code="S002")))
        r = self.client.get("/console/shops/cards.pdf?layout=1&code=S002")
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertTrue(r.content.startswith(b"%PDF"))
        self.assertEqual(self.client.get("/console/shops/cards.pdf").status_code, 200)
        csv = self.client.get("/console/shops/links.csv").content.decode("utf-8-sig")
        self.assertIn("http://testserver/j/S002.", csv)

    def test_reissue_from_shop_page_logs_out_devices(self):
        old = access.login_path(self.shop)
        self.client.post("/console/shops/S001/", {"action": "code"})
        self.shop.refresh_from_db()
        self.assertNotEqual(old, access.login_path(self.shop))

    def test_coupon_upload_review_confirm_and_void(self):
        from console.tests.test_import import HEAD, row
        from shop import tokens
        t = tokens.random_token()
        f = io.BytesIO((HEAD + row(t)).encode())
        f.name = "food.csv"
        r = self.client.post("/console/import/upload/", {"kind": "FOOD", "file": f})
        self.assertEqual(self.client.get(r["Location"]).status_code, 200)
        self.client.post(r["Location"], {"action": "confirm"})
        self.assertTrue(Coupon.objects.filter(pk=t).exists())
        self.assertEqual(self.client.get(f"/console/food/?q={tokens.short_code_of(t)}").context["found"].token, t)
        self.client.post("/console/food/void/", {"batch_id": "B1"})
        self.assertEqual(Coupon.objects.get(pk=t).status, Coupon.VOID)

    def test_settings(self):
        self.client.post("/console/settings/", {"event_name": "งานทดสอบ", "scan_open_at": "2026-12-22T08:00",
                                                "scan_close_at": "2026-12-22T20:00", "offline_alert_min": "10"})
        s = EventSetting.get()
        self.assertEqual((s.event_name, s.offline_alert_min), ("งานทดสอบ", 10))

    def test_test_scan_does_not_deduct(self):
        c = make_coupon()
        r = self.client.post("/console/api/test-scan", json.dumps({"shop": "S001", "content": qr(c)}),
                             content_type="application/json").json()
        self.assertEqual((r["result"], r["dry"]), ("OK", True))
        self.assertFalse(Redemption.objects.exists())

    def test_reset_scans_wipes_history_and_restores_coupon_uses(self):
        from shop.services import redeem
        c = make_coupon()
        self.assertEqual(redeem.scan(qr(c), self.shop)["result"], "OK")
        c.refresh_from_db()
        self.assertEqual(c.uses_left, c.max_uses - 1)
        self.assertEqual(Redemption.objects.count(), 1)
        self.client.post("/console/reset-scans/", {"confirm": "ผิด"})
        self.assertEqual(Redemption.objects.count(), 1)  # wrong confirmation: nothing happens
        self.client.post("/console/reset-scans/", {"confirm": "ลบข้อมูล"})
        self.assertEqual(Redemption.objects.count(), 0)
        c.refresh_from_db()
        self.assertEqual(c.uses_left, c.max_uses)
        self.assertTrue(Coupon.objects.exists())  # coupons / shops / links survive, only scan data goes
        self.assertTrue(access.is_issued(Shop.objects.get(code="S001")))
        self.assertTrue(AuditLog.objects.filter(action="RESET_SCANS").exists())

    def test_reset_scans_is_admin_only(self):
        self.client.force_login(self.staff)
        r = self.client.post("/console/reset-scans/", {"confirm": "ลบข้อมูล"})
        self.assertEqual(r.status_code, 403)

    def test_coupon_restore_unvoids_and_refills(self):
        from shop.services import redeem
        c = make_coupon(max_uses=2, uses_left=2)
        self.assertEqual(redeem.scan(qr(c), self.shop)["result"], "OK")
        Coupon.objects.filter(pk=c.pk).update(status=Coupon.VOID)
        self.client.post("/console/coupon/restore/", {"token": c.token, "q": c.short_code})
        c.refresh_from_db()
        self.assertEqual((c.status, c.uses_left), (Coupon.ACTIVE, c.max_uses))
        self.assertTrue(AuditLog.objects.filter(action="RESTORE_TOKEN").exists())
        self.assertEqual(redeem.scan(qr(c), self.shop)["result"], "OK")  # usable again

    def test_coupon_restore_is_admin_only(self):
        c = make_coupon()
        self.client.force_login(self.staff)
        r = self.client.post("/console/coupon/restore/", {"token": c.token})
        self.assertEqual(r.status_code, 403)

    def test_coupon_clear_history_deletes_only_that_coupons_scans(self):
        from shop.services import redeem
        c, other = make_coupon(), make_coupon()
        redeem.scan(qr(c), self.shop)
        redeem.scan(qr(other), self.shop)
        self.assertEqual(Redemption.objects.count(), 2)
        self.client.post("/console/coupon/clear-history/", {"token": c.token, "q": c.short_code})
        self.assertEqual(Redemption.objects.count(), 1)  # the other coupon's scan survives
        self.assertFalse(Redemption.objects.filter(token=c.token).exists())
        c.refresh_from_db()
        self.assertEqual(c.uses_left, c.max_uses - 1)  # uses are not refilled by history deletion
        self.assertTrue(AuditLog.objects.filter(action="CLEAR_TOKEN_SCANS").exists())

    def test_coupon_clear_history_is_admin_only(self):
        c = make_coupon()
        self.client.force_login(self.staff)
        r = self.client.post("/console/coupon/clear-history/", {"token": c.token})
        self.assertEqual(r.status_code, 403)

    def test_exports(self):
        for what in ("coupons", "redemptions", "food_scans", "water_scans", "settlement", "audit"):
            r = self.client.get(f"/console/export/{what}.csv")
            self.assertEqual(r.status_code, 200, what)
            self.assertIn("text/csv", r["Content-Type"])

    def test_map_upload_place_and_serve(self):
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (40, 30), "white").save(buf, "PNG")
        buf.seek(0)
        buf.name = "map.png"
        self.client.post("/console/map/", {"image": buf})
        self.assertEqual((SiteMap.objects.get().width, SiteMap.objects.get().height), (40, 30))
        self.assertEqual(self.client.get("/staff/map.jpg").content[:2], b"\xff\xd8")
        r = self.client.post("/console/api/map", json.dumps({"code": "S001", "x": 0.5, "y": 0.25, "label": "A1"}),
                             content_type="application/json")
        self.assertTrue(r.json()["ok"])
        self.assertEqual(self.client.get("/staff/api/map").json()["kpi"]["placed"], 1)
        bad = self.client.post("/console/api/map", json.dumps({"code": "S001", "x": 2, "y": 0}), content_type="application/json")
        self.assertEqual(bad.status_code, 400)


class StaffFlowTests(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.staff)

    def test_allocate_targets(self):
        self.client.post("/staff/allocate/", {f"t_{self.shop.id}": "120", f"n_{self.shop.id}": "hack"})
        self.shop.refresh_from_db()
        self.assertEqual((self.shop.target_qty, self.shop.name), (120, "ร้าน S001"))  # Staff-WD: target only

    def test_backfill_preview_then_save(self):
        a, b = make_coupon(), make_coupon()
        hm = f"{self._now():%H:%M}"
        codes = f"{a.short_code}\n{b.short_code}\n{a.short_code}\nZZZZ-ZZZZ"
        r = self.client.post("/staff/backfill/", {"shop": "S001", "hm": hm, "codes": codes, "action": "check"})
        self.assertEqual(r.context["n_ok"], 2)
        self.assertFalse(Redemption.objects.exists())
        r = self.client.post("/staff/backfill/", {"shop": "S001", "hm": hm, "codes": codes, "action": "save"})
        self.assertEqual(Redemption.objects.filter(result="OK", source=Redemption.BACKFILL).count(), 2)

    def _now(self):
        from django.utils import timezone
        return timezone.localtime()

    def test_reports(self):
        make_coupon()
        for fmt, ctype in (("csv", "text/csv"), ("pdf", "application/pdf"), ("xlsx", "spreadsheetml")):
            r = self.client.get(f"/staff/reports/report.{fmt}")
            self.assertIn(ctype, r["Content-Type"], fmt)
        self.assertEqual(self.client.get("/staff/reports/report.pdf?shop=W01").status_code, 200)

    def test_settle_locks_scanning_then_admin_purges(self):
        c = make_coupon()
        self.client.post("/settlement/close/")
        self.assertIsNotNone(EventSetting.get().settled_at)
        from shop.services import redeem
        self.assertEqual(redeem.scan(qr(c), self.shop)["result"], "CLOSED")
        self.assertEqual(self.client.get("/settlement.csv").status_code, 200)
        self.client.force_login(self.admin)
        self.client.post("/console/purge/", {"confirm": "ลบข้อมูล"})
        rep = PurgeReport.objects.get()
        self.assertFalse(Coupon.objects.exists())
        self.shop.refresh_from_db()
        self.assertFalse(access.is_issued(self.shop))
        self.staff.refresh_from_db()
        self.assertFalse(self.staff.is_active)
        for fmt in ("pdf", "json"):
            self.assertEqual(self.client.get(f"/console/purge/report/{rep.id}.{fmt}").status_code, 200)
