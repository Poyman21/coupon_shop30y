from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from shop.models import Coupon, EventSetting, Redemption, Shop
from shop.services import access, redeem

from .helpers import make_coupon, make_shop, open_event, qr


class RedeemTests(TestCase):
    def setUp(self):
        open_event()
        self.shop, _ = make_shop()
        self.other, _ = make_shop("S002")
        self.point, _ = make_shop("W01", Shop.WATER_POINT)
        self.dev = access.new_device(self.shop)

    def test_food_ok_then_duplicate_at_other_shop(self):
        c = make_coupon()
        self.assertEqual(redeem.scan(qr(c), self.shop, self.dev)["result"], "OK")
        r = redeem.scan(qr(c), self.other)
        self.assertEqual(r["result"], "DUPLICATE")
        self.assertIn("ร้านอื่น", r["detail"])
        self.assertNotIn("S001", r["detail"])  # never names the other shop
        c.refresh_from_db()
        self.assertEqual(c.uses_left, 0)

    def test_short_code_typed_by_hand(self):
        c = make_coupon()
        self.assertEqual(redeem.scan(c.short_code.lower(), self.shop)["result"], "OK")

    def test_wrong_type_both_ways(self):
        self.assertEqual(redeem.scan(qr(make_coupon(Coupon.WATER)), self.shop)["result"], "WRONG_TYPE")
        self.assertEqual(redeem.scan(qr(make_coupon(Coupon.FOOD)), self.point)["result"], "WRONG_TYPE")

    def test_invalid_void_expired(self):
        self.assertEqual(redeem.scan("WD30|F|XXXX", self.shop)["result"], "INVALID")
        self.assertEqual(redeem.scan("https://evil.example", self.shop)["result"], "INVALID")
        self.assertEqual(redeem.scan(qr(make_coupon(status=Coupon.VOID)), self.shop)["result"], "INVALID")
        old = make_coupon()
        Coupon.objects.filter(pk=old.pk).update(valid_to=timezone.now() - timedelta(minutes=1))
        self.assertEqual(redeem.scan(qr(old), self.shop)["result"], "EXPIRED")

    def test_closed_window_records_nothing(self):
        s = EventSetting.get()
        s.settled_at = timezone.now()
        s.save()
        r = redeem.scan(qr(make_coupon()), self.shop)
        self.assertEqual(r["result"], "CLOSED")
        self.assertFalse(Redemption.objects.exists())

    def test_offline_replay_counts_once(self):
        c = make_coupon()
        a = redeem.scan(qr(c), self.shop, self.dev, client_ref="abc")
        b = redeem.scan(qr(c), self.shop, self.dev, client_ref="abc")
        self.assertEqual((a["result"], b["result"], b["replay"]), ("OK", "OK", True))
        self.assertEqual(Redemption.objects.count(), 1)

    def test_water_hold_guard(self):
        c = make_coupon(Coupon.WATER)
        self.assertEqual(redeem.scan(qr(c), self.point)["result"], "OK")
        r = redeem.scan(qr(c), self.point)
        self.assertEqual((r["result"], r["recorded"]), ("HOLD", False))
        self.assertEqual(Redemption.objects.count(), 1)

    def test_suspended_shop(self):
        self.shop.status = Shop.SUSPENDED
        self.shop.save()
        self.assertEqual(redeem.scan(qr(make_coupon()), self.shop)["result"], "SHOP_SUSPENDED")


class DryRunTests(TestCase):
    def setUp(self):
        open_event()
        self.shop, _ = make_shop()

    def test_dry_scan_deducts_and_records_nothing(self):
        c = make_coupon()
        r = redeem.scan(qr(c), self.shop, dry=True)
        self.assertEqual((r["result"], r["dry"], r["recorded"]), ("OK", True, False))
        c.refresh_from_db()
        self.assertEqual(c.uses_left, 1)
        self.assertFalse(Redemption.objects.exists())
        redeem.scan(qr(c), self.shop)
        self.assertEqual(redeem.scan(qr(c), self.shop, dry=True)["result"], "DUPLICATE")
