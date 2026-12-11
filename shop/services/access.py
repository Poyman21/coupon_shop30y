"""Shops & water points: login links, 8-char codes and device sessions.

Per issue (version + random salt) each shop has
  * a login link  /j/<code>.<version>.<26-char MAC>  -- what the card QR holds; opening it logs
    the phone straight into that shop's app
  * an 8-character code for typing in when the QR cannot be scanned
Both are HMAC-SHA256 of SECRET_KEY + the shop's salt, so nothing secret is stored (the DB keeps
only the salt and a hash of the code). Issuing again kills the old link, the old code and every
logged-in device at once.
"""
import hashlib
import hmac
import secrets
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.utils import timezone

from shop import tokens
from shop.models import Shop, ShopDevice

ACCESS_LEN = 8
LINK_MAC_LEN = 26  # 30^26 ~ 2^127: cannot be guessed, so the link needs no lockout
JOIN_MAX_FAILS = 10
JOIN_LOCK = timedelta(minutes=15)
COOKIE = {Shop.FOOD: "shop_dev", Shop.WATER_POINT: "wp_dev"}
COOKIE_SALT = "shop-device"
COOKIE_MAX_AGE = 14 * 24 * 3600
HOME = {Shop.FOOD: "/shop/", Shop.WATER_POINT: "/water-point/"}
JOIN = {Shop.FOOD: "/shop/join/", Shop.WATER_POINT: "/water-point/join/"}
ONLINE_WINDOW = timedelta(minutes=2)


def hash_code(code):
    # HMAC with the server secret: a stolen database alone does not give the codes.
    return hmac.new(settings.SECRET_KEY.encode(), tokens.normalize_code(code).encode(), hashlib.sha256).hexdigest()


def _derive(purpose, shop, length, version=None):
    msg = f"{purpose}|{shop.code}|{version or shop.access_code_version}|{shop.login_salt}".encode()
    n = int.from_bytes(hmac.new(settings.SECRET_KEY.encode(), msg, hashlib.sha256).digest(), "big")
    out = []
    for _ in range(length):
        n, r = divmod(n, len(tokens.ALPHABET))
        out.append(tokens.ALPHABET[r])
    return "".join(out)


def is_issued(shop):
    return bool(shop.access_code_hash and shop.login_salt)


def current_code(shop):
    return _derive("code", shop, ACCESS_LEN) if is_issued(shop) else None


def pretty_code(code):
    return f"{code[:4]}-{code[4:]}" if code else "—"


def login_path(shop):
    return f"/j/{shop.code}.{shop.access_code_version}.{_derive('link', shop, LINK_MAC_LEN)}" if is_issued(shop) else None


def shop_from_login_token(token):
    """(shop, error). Constant-time MAC check; an old version is reported as such."""
    try:
        code, version, mac = (token or "").split(".")
        version = int(version)
    except ValueError:
        return None, "ลิงก์ไม่ถูกต้อง"
    shop = Shop.objects.filter(code=code).first()
    if shop is None or not is_issued(shop):
        return None, "ลิงก์ไม่ถูกต้อง หรือร้านนี้ยังไม่เปิดใช้"
    if version != shop.access_code_version:
        return None, "ลิงก์นี้ถูกเปลี่ยนแล้ว — ขอการ์ด / ลิงก์ใหม่จากผู้ดูแลระบบ"
    if not hmac.compare_digest(mac, _derive("link", shop, LINK_MAC_LEN, version)):
        return None, "ลิงก์ไม่ถูกต้อง"
    return shop, None


@transaction.atomic
def issue_code(shop):
    """New version: new link + new code. Every device of the shop is logged out at once."""
    shop.access_code_version += 1
    shop.login_salt = secrets.token_hex(16)
    code = _derive("code", shop, ACCESS_LEN)
    shop.access_code_hash = hash_code(code)
    shop.join_fails = 0
    shop.join_locked_until = None
    shop.save(update_fields=["access_code_hash", "access_code_version", "login_salt", "join_fails", "join_locked_until"])
    shop.devices.filter(revoked=False).update(revoked=True)
    return code


def join(shop_code, access_code, kind):
    """(device, error). Wrong code 10x -> that shop's join is locked 15 min."""
    shop = Shop.objects.filter(code=(shop_code or "").strip().upper(), kind=kind).first()
    if shop is None:
        return None, "ไม่พบรหัสร้าน/จุดนี้"
    now = timezone.now()
    if shop.join_locked_until and shop.join_locked_until > now:
        mins = int((shop.join_locked_until - now).total_seconds() // 60) + 1
        return None, f"กรอกรหัสผิดเกิน {JOIN_MAX_FAILS} ครั้ง ล็อกอีก {mins} นาที"
    if not shop.access_code_hash or not hmac.compare_digest(shop.access_code_hash, hash_code(access_code)):
        shop.join_fails += 1
        if shop.join_fails >= JOIN_MAX_FAILS:
            shop.join_fails = 0
            shop.join_locked_until = now + JOIN_LOCK
        shop.save(update_fields=["join_fails", "join_locked_until"])
        return None, "รหัสเข้าร้านไม่ถูกต้อง"
    if shop.status != Shop.ACTIVE:
        return None, "ร้าน/จุดนี้ถูกระงับ ติดต่อผู้ดูแลระบบ"
    shop.join_fails = 0
    shop.save(update_fields=["join_fails"])
    return new_device(shop), None


def new_device(shop):
    return ShopDevice.objects.create(shop=shop, device_label=f"เครื่อง {shop.devices.count() + 1}",
                                     access_code_version=shop.access_code_version)


def set_device_cookie(response, device):
    response.set_signed_cookie(COOKIE[device.shop.kind], str(device.id), salt=COOKIE_SALT, max_age=COOKIE_MAX_AGE,
                               httponly=True, samesite="Lax", secure=not settings.DEBUG)


def clear_device_cookie(response, kind):
    response.delete_cookie(COOKIE[kind])


def device_from_request(request, kind):
    """(device, problem). problem is None, 'none', 'revoked' or 'suspended'."""
    try:
        dev_id = request.get_signed_cookie(COOKIE[kind], salt=COOKIE_SALT, max_age=COOKIE_MAX_AGE)
    except (KeyError, signing.BadSignature):
        return None, "none"
    dev = ShopDevice.objects.select_related("shop").filter(pk=dev_id, shop__kind=kind).first()
    if dev is None:
        return None, "none"
    if dev.revoked or dev.access_code_version != dev.shop.access_code_version or not is_issued(dev.shop):
        return None, "revoked"
    if dev.shop.status != Shop.ACTIVE:
        return dev, "suspended"
    now = timezone.now()
    if now - dev.last_seen_at > timedelta(seconds=20):
        ShopDevice.objects.filter(pk=dev.pk).update(last_seen_at=now)
    return dev, None


def device_for_shop(request, shop):
    """The phone's current device for `shop`, if its cookie is still valid (re-scan = same device)."""
    dev, problem = device_from_request(request, shop.kind)
    return dev if dev and problem is None and dev.shop_id == shop.id else None
