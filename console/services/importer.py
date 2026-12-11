"""CSV import: shops (create / update by code) and paper coupons (validate -> dry run -> confirm).

Coupon files use the WD export columns (token, short_code, type, ...), so a file made inside WD can be
uploaded as is. A `<file>.manifest.json` from WD is optional: when given, its SHA-256 and row count
must match. PRIVACY: a header with any personal column is refused, and only whitelisted columns are read.
"""
import json
from datetime import datetime

from django.db import transaction
from django.utils import timezone

from console.models import ImportJob, log
from console.services.csvfile import FORBIDDEN_COLUMNS, read_csv, sha256
from shop import tokens
from shop.models import Coupon, Shop

COUPON_COLUMNS = ["token", "short_code", "type", "max_uses", "valid_from", "valid_to", "batch_id"]
SHOP_COLUMNS = ["code", "name", "zone", "kind", "target_qty"]
SHOP_IGNORED_COLUMNS = {"price_per_unit"}  # old shop files still carry a price column: accepted, ignored
# file kind -> Coupon.kind, and the `type` values a row of that file may carry
COUPON_KIND = {"FOOD": Coupon.FOOD, "WATER_COUPON": Coupon.WATER}
ROW_TYPES = {"FOOD": {"FOOD"}, "WATER_COUPON": {"WATER_COUPON", "WATER"}}


# ------------------------------------------------------------------ shops
def import_shops(data, actor="system"):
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
    log(actor, "SHOP_IMPORT", f"{created + updated} แห่ง", f"เพิ่ม {created} · ปรับ {updated}")
    return created, updated


# ------------------------------------------------------------------ coupons
def _parse_manifest(raw):
    if not raw:
        return None
    try:
        return json.loads(raw.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError):
        return {"_invalid": True}


def _validate_rows(kind, rows):
    errors, seen, seen2, clean = [], set(), set(), []
    for i, r in enumerate(rows, start=2):
        def err(msg):
            errors.append({"row": i, "reason": msg})
        if r.get("type", "").upper() not in ROW_TYPES[kind]:
            err(f"type ต้องเป็น {kind} (พบ '{r.get('type')}')")
            continue
        try:
            mu = int(r["max_uses"] or 1)
            vf, vt = datetime.fromisoformat(r["valid_from"]), datetime.fromisoformat(r["valid_to"])
        except (ValueError, KeyError):
            err("max_uses / valid_from / valid_to ไม่ถูกรูปแบบ")
            continue
        if mu < 1 or mu > 20:
            err("max_uses ต้องอยู่ระหว่าง 1–20")
            continue
        if vf.tzinfo is None or vt.tzinfo is None or vt <= vf:
            err("ช่วงเวลาไม่ถูกต้อง (ต้องมี timezone เช่น +07:00 และ valid_to หลัง valid_from)")
            continue
        if not r.get("batch_id"):
            err("ไม่มี batch_id")
            continue
        t, sc = r["token"], r["short_code"]
        if not tokens.is_token(t) or sc != tokens.short_code_of(t):
            err("token / short_code ไม่ถูกรูปแบบ")
            continue
        if t in seen or sc in seen2:
            err(f"token ซ้ำในไฟล์ ({sc})")
            continue
        seen.add(t)
        seen2.add(sc)
        clean.append({"token": t, "short_code": sc, "max_uses": mu, "valid_from": vf, "valid_to": vt,
                      "batch_id": r["batch_id"][:20]})
    return clean, errors


def analyse(kind, data, manifest_raw):
    """Pure check: header, checksum, rows, diff against the DB. Returns (clean_rows, summary)."""
    summary = {"fatal": [], "warnings": [], "errors": []}
    try:
        headers, rows = read_csv(data)
    except UnicodeDecodeError:
        summary["fatal"].append("ไฟล์ไม่ใช่ UTF-8 CSV")
        return [], summary
    summary["headers"] = headers
    forbidden = sorted(set(headers) & FORBIDDEN_COLUMNS)
    if forbidden:
        summary["fatal"].append("ปฏิเสธ: ไฟล์มีคอลัมน์ข้อมูลบุคคล (" + ", ".join(forbidden)
                                + ") — รับได้เฉพาะ token / short code")
    extra = [h for h in headers if h not in COUPON_COLUMNS and h not in forbidden]
    missing = [c for c in COUPON_COLUMNS if c not in headers]
    if extra:
        summary["fatal"].append("ปฏิเสธ: มีคอลัมน์นอก spec: " + ", ".join(extra))
    if missing:
        summary["fatal"].append("ขาดคอลัมน์: " + ", ".join(missing))
    if summary["fatal"]:
        return [], summary

    manifest = _parse_manifest(manifest_raw)
    if manifest is None:
        summary["warnings"].append("ไม่มีไฟล์ manifest (.manifest.json) — ตรวจ checksum ไม่ได้ว่าไฟล์ถูกแก้หรือไม่")
    elif manifest.get("_invalid"):
        summary["fatal"].append("manifest อ่านไม่ได้")
    else:
        if manifest.get("sha256") != sha256(data):
            summary["fatal"].append("checksum SHA-256 ไม่ตรงกับ manifest — ไฟล์อาจถูกแก้ไข")
        if manifest.get("rows") != len(rows):
            summary["fatal"].append(f"จำนวนแถวไม่ตรง manifest ({len(rows)} ≠ {manifest.get('rows')})")
        if manifest.get("kind") not in (None, kind):
            summary["fatal"].append(f"manifest เป็นของไฟล์ประเภท {manifest.get('kind')} ไม่ใช่ {kind}")
        summary["manifest_ok"] = not summary["fatal"]
    if summary["fatal"]:
        return [], summary

    clean, errors = _validate_rows(kind, rows)
    summary["errors"] = errors[:100]
    summary["error_count"] = len(errors)
    if errors:
        summary["fatal"].append(f"มี {len(errors)} แถวไม่ถูกต้อง — แก้ไฟล์แล้วอัปโหลดใหม่")
        return [], summary

    # diff against what is already in the system
    batches = {r["batch_id"] for r in clean}
    existing = {c.token: c for c in Coupon.objects.filter(batch_id__in=batches)}
    if Coupon.objects.exclude(batch_id__in=batches).filter(token__in=[r["token"] for r in clean]).exists() or \
            Coupon.objects.exclude(batch_id__in=batches).filter(short_code__in=[r["short_code"] for r in clean]).exists():
        summary["fatal"].append("token / short_code ชนกับคูปองของ batch อื่นที่มีอยู่แล้ว")
    wrong = {c.batch_id for c in existing.values() if c.kind != COUPON_KIND[kind]}
    if wrong:
        summary["fatal"].append("batch " + ", ".join(sorted(wrong)) + " มีอยู่แล้วเป็นคูปองอีกประเภท")
    new = changed = same = 0
    for r in clean:
        c = existing.get(r["token"])
        if c is None:
            new += 1
        elif (c.max_uses, c.valid_from, c.valid_to) != (r["max_uses"], r["valid_from"], r["valid_to"]):
            changed += 1
        else:
            same += 1
    in_file = {r["token"] for r in clean}
    missing_rows = [k for k, c in existing.items() if k not in in_file and c.status == Coupon.ACTIVE]
    summary.update(rows=len(clean), new=new, changed=changed, same=same, missing=len(missing_rows),
                   batches=sorted(batches))
    if clean and same == len(clean) and not missing_rows:
        summary["warnings"].append("ไฟล์นี้เคยนำเข้าแล้ว — ยืนยันได้ จะไม่เกิดแถวซ้ำ")
    return clean, summary


def stage(kind, filename, data, manifest_raw, actor):
    _, summary = analyse(kind, data, manifest_raw)
    status = "REJECTED" if summary["fatal"] else "DRY_RUN"
    job = ImportJob.objects.create(kind=kind, filename=filename[:200], sha256=sha256(data),
                                   data=data if status == "DRY_RUN" else None,
                                   manifest=_parse_manifest(manifest_raw), status=status, summary=summary,
                                   created_by=actor)
    log(actor, "IMPORT_" + ("REJECT" if status == "REJECTED" else "DRY_RUN"), f"{kind} {filename}",
        "; ".join(summary["fatal"])[:500] if status == "REJECTED"
        else f"ใหม่ {summary['new']:,} · เปลี่ยน {summary['changed']:,} · เดิม {summary['same']:,}")
    return job


@transaction.atomic
def apply(job, actor, void_missing=False):
    if job.status != "DRY_RUN":
        raise ValueError("งานนำเข้านี้ไม่อยู่ในสถานะรอยืนยัน")
    # re-check: the DB may have changed since the dry run
    clean, summary = analyse(job.kind, bytes(job.data), json.dumps(job.manifest).encode() if job.manifest else None)
    if summary["fatal"]:
        raise ValueError("; ".join(summary["fatal"]))
    existing = {c.token: c for c in Coupon.objects.filter(batch_id__in={r["batch_id"] for r in clean})}
    create, update = [], []
    for r in clean:
        c = existing.get(r["token"])
        if c is None:
            create.append(Coupon(kind=COUPON_KIND[job.kind], uses_left=r["max_uses"], **r))
            continue
        delta = r["max_uses"] - c.max_uses
        if delta or c.valid_from != r["valid_from"] or c.valid_to != r["valid_to"]:
            c.max_uses = r["max_uses"]
            c.uses_left = max(0, c.uses_left + delta)  # keep what has been used
            c.valid_from, c.valid_to = r["valid_from"], r["valid_to"]
            update.append(c)
    Coupon.objects.bulk_create(create, batch_size=1000)
    Coupon.objects.bulk_update(update, ["max_uses", "uses_left", "valid_from", "valid_to"], batch_size=1000)
    voided = 0
    if void_missing:
        in_file = {r["token"] for r in clean}
        missing = [k for k, c in existing.items() if k not in in_file and c.status == Coupon.ACTIVE]
        voided = Coupon.objects.filter(pk__in=missing).update(status=Coupon.VOID)
    job.status = "APPLIED"
    job.applied_at = timezone.now()
    job.data = None  # the staged file holds every token: drop it once applied
    job.summary = dict(job.summary, applied={"created": len(create), "updated": len(update), "voided": voided})
    job.save()
    log(actor, "IMPORT_APPLY", f"{job.kind} {job.filename}",
        f"เพิ่ม {len(create):,} · ปรับ {len(update):,} · ยกเลิก {voided:,}")
    return len(create), len(update), voided


def cancel(job, actor):
    job.status = "CANCELLED"
    job.data = None
    job.save()
    log(actor, "IMPORT_CANCEL", f"{job.kind} {job.filename}")
