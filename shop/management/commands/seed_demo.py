"""Demo data for development: shops, water points and random coupons (no personal data at all).

  python manage.py seed_demo            # adds what is missing
  python manage.py seed_demo --reset    # wipes shops / coupons / scans first
"""
from datetime import datetime, time, timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from shop import tokens
from shop.models import Coupon, EventSetting, Redemption, Shop, ShopDevice
from shop.services import access

ZONES = ["A", "B", "C"]
FOODS = ["ข้าวมันไก่", "ก๋วยเตี๋ยวเรือ", "ข้าวขาหมู", "ผัดไทย", "ส้มตำ", "ข้าวกะเพรา", "ขนมจีน", "ข้าวหมูแดง"]


class Command(BaseCommand):
    help = "Create demo shops, water points, coupons and staff accounts (dev only)"

    def add_arguments(self, p):
        p.add_argument("--reset", action="store_true")
        p.add_argument("--food", type=int, default=400)
        p.add_argument("--water", type=int, default=300)

    @transaction.atomic
    def handle(self, *a, reset=False, food=400, water=300, **kw):
        if reset:
            Redemption.objects.all().delete()
            ShopDevice.objects.all().delete()
            Shop.objects.all().delete()
            Coupon.objects.all().delete()
        today = timezone.localdate()
        tz = timezone.get_current_timezone()
        o = timezone.make_aware(datetime.combine(today, time(0, 0)), tz)
        c = o + timedelta(days=1) - timedelta(seconds=1)
        s = EventSetting.get()
        s.scan_open_at, s.scan_close_at, s.settled_at = o, c, None
        s.save()

        for i, name in enumerate(FOODS, start=1):
            Shop.objects.get_or_create(code=f"S{i:03d}", defaults={"name": f"ร้าน{name}", "zone": ZONES[i % 3],
                                                                    "kind": Shop.FOOD, "target_qty": 50})
        for i in range(1, 4):
            Shop.objects.get_or_create(code=f"W{i:02d}", defaults={"name": f"จุดแจกน้ำ {i}", "zone": ZONES[i % 3],
                                                                    "kind": Shop.WATER_POINT})
        for sh in Shop.objects.all():
            if not access.is_issued(sh):
                access.issue_code(sh)

        have = set(Coupon.objects.values_list("token", flat=True))
        shorts = set(Coupon.objects.values_list("short_code", flat=True))
        new = []
        for kind, n, batch in ((Coupon.FOOD, food, "DEMO-F"), (Coupon.WATER, water, "DEMO-W")):
            n -= Coupon.objects.filter(kind=kind).count()
            for t, sc in tokens.new_tokens(max(0, n), have, shorts):
                have.add(t)
                shorts.add(sc)
                new.append(Coupon(token=t, short_code=sc, kind=kind, valid_from=o, valid_to=c, batch_id=batch))
        Coupon.objects.bulk_create(new)

        User = get_user_model()
        if not User.objects.filter(username="admin").exists():
            User.objects.create_superuser("admin", password="admin123")
        if not User.objects.filter(username="staff01").exists():
            User.objects.create_user("staff01", password="staff123", is_staff=True)

        self.stdout.write(self.style.SUCCESS(
            f"shops {Shop.objects.count()} · coupons {Coupon.objects.count()} · scan window {today} 00:00–23:59"))
        self.stdout.write("staff login: admin / admin123 (superuser) · staff01 / staff123")
        self.stdout.write("shop login links + QR cards: /console/shops/")
