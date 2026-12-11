"""CSV import of coupons and shops.

Coupon files use the same columns as the WD export (token, short_code, type, ...), so a file made
inside WD can be uploaded as is. PRIVACY: a file whose header has any personal column is refused,
and only whitelisted columns are read.
"""
import csv
import io
import re
from datetime import datetime

from django.db import transaction

from shop import tokens
from shop.models import Coupon, Shop

COUPON_COLUMNS = ["token", "short_code", "type", "max_uses", "valid_from", "valid_to", "batch_id"]
COUPON_TYPES = {"FOOD": Coupon.FOOD, "WATER_COUPON": Coupon.WATER, "WATER": Coupon.WATER}
SHOP_COLUMNS = ["code", "name", "zone", "kind", "target_qty"]
SHOP_IGNORED_COLUMNS = {"price_per_unit"}
FORBIDDEN_COLUMNS = {
    "employee_id", "employeeid", "emp_id", "empid", "employee", "staff_id",
    "name", "full_name", "first_name", "last_name", "surname", "nickname",
    "manager", "manager_name", "supervisor", "department", "dept", "section",
    "email", "phone", "mobile", "id_card", "citizen_id",
    "รหัสพนักงาน", "ชื่อ", "ชื่อพนักงาน", "นามสกุล", "หัวหน้า", "หัวหน้างาน", "แผนก", "ฝ่าย",
}


def norm_header(h):
    return re.sub(r"[\s\-]+", "_", (h or "").strip().lstrip("\ufeff").lower())


def read_csv(data):
    """bytes -> (normalised headers, rows as dicts keyed by normalised header)."""
    reader = csv.reader(io.StringIO(data.decode("utf-8-sig")))
    try:
        headers = [norm_header(h) for h in next(reader)]
    except StopIteration:
        return [], []
    rows = [{h: (raw[i].strip() if i < len(raw) else "") for i, h in enumerate(headers)}
            for raw in reader if any(c.strip() for c in raw)]
    return headers, rows


def import_coupons(data):
    """Add new coupons; a token already in the system is skipped. Returns (added, skipped)."""
    headers, rows = read_csv(data)
    if set(headers) & FORBIDDEN_COLUMNS:
        raise ValueError("ไฟล์มีคอลัมน์ข้อมูลบุคคล — ไม่รับ")
    if headers != COUPON_COLUMNS:
        raise ValueError("หัวคอลัมน์ต้องเป็น " + ",".join(COUPON_COLUMNS))
    new = []
    for n, r in enumerate(rows, start=2):
        kind = COUPON_TYPES.get(r["type"].upper())
        if kind is None or not tokens.is_token(r["token"]) or r["short_code"] != tokens.short_code_of(r["token"]):
            raise ValueError(f"แถว {n}: token / short_code / type ไม่ถูกต้อง")
        try:
            uses = int(r["max_uses"] or 1)
            vf, vt = datetime.fromisoformat(r["valid_from"]), datetime.fromisoformat(r["valid_to"])
        except ValueError:
            raise ValueError(f"แถว {n}: max_uses / valid_from / valid_to ไม่ถูกต้อง")
        if vf.tzinfo is None or vt.tzinfo is None or uses < 1:
            raise ValueError(f"แถว {n}: เวลาต้องมี timezone (เช่น +07:00) และ max_uses ≥ 1")
        new.append(Coupon(token=r["token"], kind=kind, short_code=r["short_code"], max_uses=uses, uses_left=uses,
                          valid_from=vf, valid_to=vt, batch_id=r["batch_id"][:20]))
    with transaction.atomic():
        taken = set(Coupon.objects.filter(pk__in=[c.token for c in new]).values_list("pk", flat=True))
        fresh = [c for c in new if c.token not in taken]
        Coupon.objects.bulk_create(fresh, batch_size=1000)
    return len(fresh), len(new) - len(fresh)


def import_shops(data):
    """Create or update shops by code. Returns (created, updated)."""
    headers, rows = read_csv(data)
    if set(headers) & (FORBIDDEN_COLUMNS - {"name"}):  # "name" here is the SHOP's name
        raise ValueError("ไฟล์มีคอลัมน์ข้อมูลบุคคล — ไม่รับ")
    if set(headers) - SHOP_IGNORED_COLUMNS != set(SHOP_COLUMNS):
        raise ValueError("หัวคอลัมน์ต้องเป็น " + ",".join(SHOP_COLUMNS))
    created = updated = 0
    with transaction.atomic():
        for r in rows:
            kind = r["kind"].upper()
            if kind not in (Shop.FOOD, Shop.WATER_POINT):
                raise ValueError(f"kind ต้องเป็น FOOD หรือ WATER_POINT ({r['code']})")
            try:
                target = int(r["target_qty"]) if r["target_qty"] else None
                if target is not None and target < 0:
                    raise ValueError
            except ValueError:
                raise ValueError(f"target_qty ไม่ถูกต้อง ({r['code']})")
            _, is_new = Shop.objects.update_or_create(
                code=r["code"].upper(), defaults={"name": r["name"], "zone": r["zone"], "kind": kind, "target_qty": target})
            created += is_new
            updated += not is_new
    return created, updated
