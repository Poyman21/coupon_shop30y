from datetime import timedelta

from django.utils import timezone

from shop import tokens
from shop.models import Coupon, EventSetting, Shop
from shop.services import access


def open_event():
    s = EventSetting.get()
    now = timezone.now()
    s.scan_open_at, s.scan_close_at = now - timedelta(hours=1), now + timedelta(hours=1)
    s.save()
    return s


def make_shop(code="S001", kind=Shop.FOOD, **kw):
    sh = Shop.objects.create(code=code, name=f"ร้าน {code}", kind=kind, **kw)
    code8 = access.issue_code(sh)
    return sh, code8


def make_coupon(kind=Coupon.FOOD, **kw):
    t = tokens.random_token()
    now = timezone.now()
    return Coupon.objects.create(token=t, short_code=tokens.short_code_of(t), kind=kind,
                                 valid_from=now - timedelta(days=1), valid_to=now + timedelta(days=1),
                                 batch_id="T", **kw)


def qr(c):
    return tokens.qr_content(tokens.KIND_FOOD if c.kind == Coupon.FOOD else tokens.KIND_WATER, c.token)
