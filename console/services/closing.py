"""Close the books (lock scanning + settlement file) and purge the data after the event."""
import json

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from console.models import ImportJob, PurgeReport, log
from console.services import pdfkit as pk, stats
from console.services.csvfile import iso, sha256, write_csv
from shop.models import Coupon, EventSetting, Redemption, Shop, ShopDevice

# totals per shop only, never per token. Quantities only -- payment is worked out by Finance from `qty`.
SETTLEMENT_COLUMNS = ["shop_code", "shop_name", "zone", "kind", "target_qty", "qty"]


def settlement_csv():
    return write_csv(stats.settlement_rows(), SETTLEMENT_COLUMNS)


def settlement_name():
    return f"settlement_{timezone.localtime():%Y%m%d}.csv"


@transaction.atomic
def close(actor):
    s = EventSetting.get()
    if s.settled_at:
        raise ValueError("ปิดยอดไปแล้ว")
    s.settled_at = timezone.now()
    s.settled_by = actor
    s.save()
    data = settlement_csv()
    log(actor, "SETTLE", settlement_name(), f"ปิดยอด · ล็อกการสแกน · sha256 {sha256(data)[:12]}…")


def reopen(actor):
    s = EventSetting.get()
    if s.purged_at:
        raise ValueError("ล้างข้อมูลแล้ว — เปิดยอดอีกไม่ได้")
    s.settled_at = None
    s.settled_by = ""
    s.save()
    log(actor, "SETTLE_REOPEN", "", "เปิดยอดอีกครั้ง")


def purge_counts():
    User = get_user_model()
    return {"Coupon": Coupon.objects.count(), "Redemption": Redemption.objects.count(),
            "ShopDevice": ShopDevice.objects.count(), "ImportJob": ImportJob.objects.count(),
            "Staff ที่เปิดอยู่": User.objects.filter(is_staff=True, is_superuser=False, is_active=True).count()}


@transaction.atomic
def purge(actor):
    s = EventSetting.get()
    if not s.settled_at:
        raise ValueError("ต้องปิดยอดก่อนล้างข้อมูล")
    counts = purge_counts()
    del counts["Staff ที่เปิดอยู่"]
    Redemption.objects.all().delete()
    Coupon.objects.all().delete()
    ShopDevice.objects.all().delete()
    ImportJob.objects.all().delete()
    # codes + login links die with the salt (both are derived from it)
    counts["Shop access codes"] = Shop.objects.exclude(access_code_hash="").update(
        access_code_hash="", login_salt="", join_fails=0, join_locked_until=None)
    counts["Staff accounts closed"] = get_user_model().objects.filter(
        is_staff=True, is_superuser=False, is_active=True).update(is_active=False)
    s.purged_at = timezone.now()
    s.save()
    rep = PurgeReport.objects.create(actor=actor, counts=counts)
    log(actor, "PURGE", f"report #{rep.id}", ", ".join(f"{k} {v:,}" for k, v in counts.items()))
    return rep


@transaction.atomic
def reset_scans(actor):
    """Pre-event reset after a test round: wipe every scan record and hand the uses they deducted back
    to the coupons. Coupons, shops, login links and the map stay exactly as they are."""
    n = Redemption.objects.count()
    Redemption.objects.all().delete()
    coupons = Coupon.objects.all().update(uses_left=F("max_uses"))
    log(actor, "RESET_SCANS", "-", f"ลบประวัติสแกน {n:,} รายการ · คืนสิทธิ์คูปอง {coupons:,} ใบ")
    return n, coupons


def report_json(rep):
    return json.dumps({"system": "coupon_web console", "report_id": rep.id,
                       "purged_at": iso(timezone.localtime(rep.created_at)), "by": rep.actor,
                       "deleted_rows": rep.counts, "note": "จำนวนแถวที่ลบต่อตาราง ไม่มีค่าข้อมูลที่ถูกลบ"},
                      ensure_ascii=False, indent=2)


def report_pdf(rep):
    pdf = pk.new_pdf(title=f"รายงานการลบข้อมูล #{rep.id}")
    pdf.add_page()
    pk.text(pdf, 20, 20, "รายงานการลบข้อมูล · ระบบคูปอง", size=18, bold=True)
    pk.text(pdf, 20, 31, f"รายงาน #{rep.id} · {timezone.localtime(rep.created_at):%Y-%m-%d %H:%M:%S} · ผู้สั่ง {rep.actor}",
            size=10, color=pk.MUTED)
    y = 46
    pk.text(pdf, 20, y, "ตาราง / รายการ", size=10, bold=True)
    pk.text(pdf, 130, y, "จำนวนที่ลบ", size=10, bold=True, w=50, align="R")
    y += 8
    for k, v in rep.counts.items():
        pk.text(pdf, 20, y, k, size=11)
        pk.text(pdf, 130, y, f"{v:,}", size=11, w=50, align="R")
        y += 7
    pk.text(pdf, 20, y + 8, "นับจำนวนแถวเท่านั้น ไม่มีค่าข้อมูลที่ถูกลบในรายงานนี้ · ขอหนังสือยืนยันการลบจากผู้ให้บริการ Host",
            size=9, color=pk.MUTED)
    return bytes(pdf.output())
