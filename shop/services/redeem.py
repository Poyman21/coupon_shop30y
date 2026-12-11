"""Redemption rules: food coupons at food shops, water coupons at water points.

Concurrency: the deduction is ONE conditional UPDATE (`uses_left > 0` -> `uses_left - 1`), so when
two shops scan the same coupon at the same moment exactly one wins and the other sees DUPLICATE.
Works the same on SQLite and Postgres.
"""
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from shop import tokens
from shop.models import Coupon, EventSetting, Redemption, Shop

WATER_GUARD = timedelta(seconds=5)  # same water coupon still in front of the camera -> say so, record nothing
MAX_QUEUE_AGE = timedelta(hours=14)

MESSAGES = {
    "OK": "บันทึกแล้ว +1",
    "DUPLICATE": "คูปองถูกใช้แล้ว · ไม่นับยอด",
    "INVALID": "QR / คูปองไม่ถูกต้อง",
    "EXPIRED": "อยู่นอกช่วงเวลาที่ใช้ได้",
    "WRONG_TYPE": "ผิดประเภท",
    "SHOP_SUSPENDED": "ร้าน/จุดนี้ถูกระงับ",
}


def _hm(dt):
    return f"{timezone.localtime(dt):%H:%M}"


def queued_at(age_ms):
    """When a queued scan was made: the phone sends how long ago it scanned (a duration, so a phone
    with a wrong clock still gives the right answer). None = not a usable age."""
    try:
        age = timedelta(milliseconds=max(0, int(age_ms)))
    except (TypeError, ValueError):
        return None
    return timezone.now() - min(age, MAX_QUEUE_AGE)


def _find_coupon(vkind, value):
    """A coupon from a WD30 QR, a typed token or a typed short code."""
    if vkind in (tokens.KIND_FOOD, tokens.KIND_WATER):
        return Coupon.objects.filter(pk=value).first()
    if vkind == "RAW":
        if tokens.is_token(value):
            return Coupon.objects.filter(pk=value).first()
        if tokens.is_short(value):
            return Coupon.objects.filter(short_code=f"{value[:4]}-{value[4:]}").first()
    return None


def scan(content, shop, device=None, client_ref="", at=None, source=Redemption.APP, dry=False, guard=True):
    """Scan one coupon at `shop` (food shop or water point). Returns a dict for the UI.

    Never says WHICH other shop used a coupon -- only "another shop" + time.
    dry=True: say what the scan would give, deduct and record nothing (Admin test scan, backfill preview).
    guard=False: skip the water "same coupon still in front of the camera" check (backfill).
    """
    at = at or timezone.now()
    rkind = Redemption.FOOD if shop.is_food else Redemption.WATER
    want = Coupon.FOOD if shop.is_food else Coupon.WATER

    if device and client_ref:  # offline queue resend: same answer, never a second deduction
        prev = Redemption.objects.filter(device=device, client_ref=client_ref).first()
        if prev:
            return _payload(prev.result, Coupon.objects.filter(pk=prev.token).first(), shop, prev.created_at, True)

    ok, why = EventSetting.get().is_open(at)
    if not ok:
        return {"result": "CLOSED", "ok": False, "title": why, "detail": "", "recorded": False}

    vkind, value = tokens.parse_qr(content)
    c = _find_coupon(vkind, value) if vkind else None
    if c is None:
        res = "INVALID"
    elif c.kind != want:
        res = "WRONG_TYPE"
    elif shop.status != Shop.ACTIVE:
        res = "SHOP_SUSPENDED"
    elif c.status != Coupon.ACTIVE:
        res = "INVALID"
    elif not (c.valid_from <= at <= c.valid_to):
        res = "EXPIRED"
    else:
        res = None

    if dry:
        if res is None:
            res = "OK" if c.uses_left > 0 else "DUPLICATE"
        return dict(_payload(res, c, shop, at), dry=True, recorded=False)

    if res is None and guard and not shop.is_food and Redemption.objects.filter(
            kind=rkind, token=c.token, shop=shop, result="OK", received_at__gte=timezone.now() - WATER_GUARD).exists():
        p = _payload("HOLD", c, shop, at)
        p["recorded"] = False
        return p

    try:
        with transaction.atomic():
            if res is None:
                won = Coupon.objects.filter(pk=c.pk, status=Coupon.ACTIVE, uses_left__gt=0) \
                    .update(uses_left=F("uses_left") - 1)
                res = "OK" if won else "DUPLICATE"
            Redemption.objects.create(kind=rkind, token=c.token if c else "", shop=shop, device=device, result=res,
                                      created_at=at, client_ref=client_ref or "", source=source)
    except IntegrityError:  # the same client_ref raced in twice
        prev = Redemption.objects.get(device=device, client_ref=client_ref)
        return _payload(prev.result, c, shop, prev.created_at, True)
    return _payload(res, c, shop, at)


def _payload(res, c, shop, at, replay=False):
    short = c.short_code if c else ""
    food = shop.is_food
    place = "ร้าน" if food else "จุด"
    p = {"result": res, "ok": res == "OK", "title": MESSAGES.get(res, res), "short": short, "time": _hm(at),
         "replay": replay, "recorded": True, "detail": ""}
    if res == "OK":
        p["title"] = "บันทึกแล้ว +1" if food else "บันทึกแล้ว · แจกน้ำ 1 ขวด"
        p["detail"] = f"{short} · มอบอาหารได้เลย" if food else short
    elif res == "HOLD":
        p["title"] = "คูปองเดิม · บันทึกไปแล้วเมื่อครู่"
        p["detail"] = f"{short} · ไม่นับซ้ำ"
    elif res == "DUPLICATE":
        first = Redemption.objects.filter(token=c.token, result="OK").order_by("created_at").first() if c else None
        if first and first.shop_id == shop.id:
            p["detail"] = f"{short} · สแกนที่{place}นี้แล้ว เวลา {_hm(first.created_at)}"
        elif first:
            p["detail"] = f"{short} · ใช้แล้วที่{place}อื่น เวลา {_hm(first.created_at)}"
        else:
            p["detail"] = f"{short} · คูปองถูกใช้ไปแล้ว"
    elif res == "WRONG_TYPE":
        p["title"] = "นี่คือคูปองน้ำดื่ม" if food else "นี่คือคูปองอาหาร"
        p["detail"] = f"{short} · " + ("ใช้ที่จุดแจกน้ำเท่านั้น" if food else "ใช้ที่ร้านอาหารเท่านั้น")
    elif res == "EXPIRED":
        p["detail"] = f"{short} · คูปองใช้ได้เฉพาะช่วงเวลางาน"
    elif res == "INVALID":
        p["detail"] = "ไม่พบคูปองนี้ในระบบ หรือถูกยกเลิก"
    return p
