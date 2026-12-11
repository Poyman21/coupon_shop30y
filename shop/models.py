"""coupon_web data.

PRIVACY: there is deliberately no employee table and no employee column (employee_id / name /
manager / department) anywhere here. A coupon is a random token + the short code printed on it;
nothing links it to a person. tests/test_privacy.py checks the real schema to keep it that way.
"""
from datetime import datetime, time

from django.conf import settings
from django.db import models
from django.utils import timezone


def default_window():
    d = datetime.strptime(settings.EVENT_DATE, "%Y-%m-%d").date()
    tz = timezone.get_current_timezone()
    return (timezone.make_aware(datetime.combine(d, time(8, 0)), tz),
            timezone.make_aware(datetime.combine(d, time(20, 0)), tz))


class EventSetting(models.Model):
    """Singleton (pk=1): the event name and when scanning is open."""
    event_name = models.CharField(max_length=120, default="งานครบรอบ 30 ปี")
    scan_open_at = models.DateTimeField()
    scan_close_at = models.DateTimeField()
    # alert when a shop / water point has not been heard from for this long while scanning is open (0 = off)
    offline_alert_min = models.PositiveSmallIntegerField(default=5)
    settled_at = models.DateTimeField(null=True, blank=True, help_text="ตั้งค่าแล้วจะล็อกการสแกน (ปิดยอด)")
    settled_by = models.CharField(max_length=60, blank=True)
    purged_at = models.DateTimeField(null=True, blank=True, help_text="ล้างข้อมูลหลังจบงานแล้ว")

    class Meta:
        verbose_name = verbose_name_plural = "ตั้งค่างาน"

    def __str__(self):
        return self.event_name

    @classmethod
    def get(cls):
        obj = cls.objects.filter(pk=1).first()
        if obj is None:
            o, c = default_window()
            obj = cls.objects.create(pk=1, scan_open_at=o, scan_close_at=c)
        return obj

    def is_open(self, at=None):
        """(open, reason): inside the scan window and not settled yet."""
        at = at or timezone.now()
        if self.settled_at or self.purged_at:
            return False, "ปิดยอดแล้ว — ล็อกการสแกน"
        if at < self.scan_open_at:
            return False, f"ยังไม่เปิดสแกน (เปิด {timezone.localtime(self.scan_open_at):%d/%m %H:%M})"
        if at > self.scan_close_at:
            return False, f"ปิดการสแกนแล้ว ({timezone.localtime(self.scan_close_at):%d/%m %H:%M})"
        return True, ""


class Coupon(models.Model):
    """One paper coupon: food (used at a food shop) or water (used at a water point)."""
    ACTIVE, VOID = "ACTIVE", "VOID"
    FOOD, WATER = "FOOD", "WATER"
    KINDS = [(FOOD, "อาหาร"), (WATER, "น้ำดื่ม")]
    token = models.CharField(primary_key=True, max_length=16)
    kind = models.CharField(max_length=5, choices=KINDS, default=FOOD, db_index=True)
    short_code = models.CharField(max_length=9, unique=True, help_text="รหัสอ้างอิงบนคูปอง XXXX-XXXX")
    max_uses = models.PositiveSmallIntegerField(default=1)
    uses_left = models.PositiveSmallIntegerField(default=1)
    valid_from = models.DateTimeField()
    valid_to = models.DateTimeField()
    batch_id = models.CharField(max_length=20, db_index=True)
    status = models.CharField(max_length=10, choices=[(ACTIVE, "ใช้ได้"), (VOID, "ยกเลิก")], default=ACTIVE)
    imported_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = verbose_name_plural = "คูปอง"

    def __str__(self):
        return self.short_code


class Shop(models.Model):
    FOOD, WATER_POINT = "FOOD", "WATER_POINT"
    KINDS = [(FOOD, "ร้านอาหาร"), (WATER_POINT, "จุดแจกน้ำ")]
    ACTIVE, SUSPENDED = "ACTIVE", "SUSPENDED"
    code = models.CharField(max_length=10, unique=True, help_text="เช่น S001 / W01")
    name = models.CharField(max_length=120)
    zone = models.CharField(max_length=40, blank=True)
    kind = models.CharField(max_length=12, choices=KINDS, default=FOOD)
    target_qty = models.PositiveIntegerField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=[(ACTIVE, "ใช้งาน"), (SUSPENDED, "ระงับ")], default=ACTIVE)
    # login link + 8-char code are derived from SECRET_KEY + this salt/version; only a hash is stored
    access_code_hash = models.CharField(max_length=64, blank=True, editable=False)
    access_code_version = models.PositiveIntegerField(default=0, editable=False)
    login_salt = models.CharField(max_length=32, blank=True, editable=False)
    join_fails = models.PositiveSmallIntegerField(default=0, editable=False)
    join_locked_until = models.DateTimeField(null=True, blank=True, editable=False)
    # position on the site map, as fractions (0..1) of the image's width / height
    map_x = models.FloatField(null=True, blank=True)
    map_y = models.FloatField(null=True, blank=True)
    map_label = models.CharField(max_length=16, blank=True)

    class Meta:
        ordering = ["kind", "code"]
        verbose_name = verbose_name_plural = "ร้าน / จุดแจกน้ำ"

    def __str__(self):
        return f"{self.code} {self.name}"

    @property
    def is_food(self):
        return self.kind == self.FOOD


class ShopDevice(models.Model):
    # PRIVACY: no IP, no hardware id, no person -- just "เครื่อง 3".
    shop = models.ForeignKey(Shop, on_delete=models.CASCADE, related_name="devices")
    device_label = models.CharField(max_length=40)
    access_code_version = models.PositiveIntegerField()
    first_seen_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(default=timezone.now)
    revoked = models.BooleanField(default=False)

    class Meta:
        verbose_name = verbose_name_plural = "เครื่องของร้าน"

    def __str__(self):
        return f"{self.shop.code} · {self.device_label}"


class Redemption(models.Model):
    FOOD, WATER = "FOOD", "WATER"
    # APP = scanned online · QUEUE = scanned offline, sent later from the phone's queue
    # BACKFILL = paper coupon a shop kept, entered later by Admin / Staff-WD
    APP, QUEUE, BACKFILL = "APP", "QUEUE", "BACKFILL"
    SOURCE_LABELS = {APP: "สแกนออนไลน์", QUEUE: "คิวออฟไลน์", BACKFILL: "เก็บตก"}
    kind = models.CharField(max_length=5)
    token = models.CharField(max_length=16, blank=True)
    shop = models.ForeignKey(Shop, on_delete=models.CASCADE, related_name="redemptions")
    device = models.ForeignKey(ShopDevice, null=True, blank=True, on_delete=models.SET_NULL)
    result = models.CharField(max_length=16)
    created_at = models.DateTimeField(db_index=True)       # when it was scanned
    received_at = models.DateTimeField(auto_now_add=True)  # when the server got it
    client_ref = models.CharField(max_length=40, blank=True)  # idempotency key from the offline queue
    source = models.CharField(max_length=8, default=APP)

    class Meta:
        verbose_name = verbose_name_plural = "การสแกน"
        indexes = [models.Index(fields=["shop", "result"]), models.Index(fields=["token", "result"]),
                   models.Index(fields=["kind", "result", "created_at"])]
        constraints = [models.UniqueConstraint(fields=["device", "client_ref"], condition=~models.Q(client_ref=""),
                                               name="uniq_device_client_ref")]
