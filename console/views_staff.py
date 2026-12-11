"""Staff pages (/staff/*): dashboards, monitors, shop detail, shop targets, reports, backfill."""
from datetime import datetime

from django.contrib import messages
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from console.models import AuditLog, log
from console.perms import ADMIN, admin_or_staff, can_adjust_targets, forbidden, monitor_roles, role_of
from console.services import reports as report_svc, stats
from console.services.csvfile import write_csv
from shop.models import Coupon, EventSetting, Redemption, Shop
from shop.services import redeem


@monitor_roles
def dashboard_food(request):
    return render(request, "console/dash_food.html", {"nav": "dash"})


@monitor_roles
def dashboard_water(request):
    return render(request, "console/dash_water.html", {"nav": "dash"})


@monitor_roles
def monitor_shops(request):
    return render(request, "console/monitor_shops.html", {
        "nav": "monitor", "zones": sorted(set(Shop.objects.filter(kind=Shop.FOOD).values_list("zone", flat=True)))})


@monitor_roles
def monitor_points(request):
    return render(request, "console/monitor_points.html", {"nav": "monitor"})


@monitor_roles
def shop_detail(request, code):
    return render(request, "console/staff_shop.html", {"nav": "monitor", "sh": get_object_or_404(Shop, code=code)})


# ------------------------------------------------------------------ JSON for polling
@monitor_roles
def api_food(request):
    return JsonResponse(stats.food_summary())


@monitor_roles
def api_water(request):
    return JsonResponse(stats.water_summary())


@monitor_roles
def api_shop(request, code):
    sh = Shop.objects.filter(code=code).first()
    if not sh:
        return JsonResponse({"error": "not found"}, status=404)
    return JsonResponse(stats.shop_detail(sh, recent=30))


# ------------------------------------------------------------------ shop settings (every shop on one page)
SHOP_SETTING_ACTIONS = ("TARGET_SET", "SHOP_SET")


def _int_or_none(v):
    v = (v or "").strip().replace(",", "")
    if v == "":
        return None
    n = int(v)
    if n < 0:
        raise ValueError
    return n


@admin_or_staff
def allocate(request):
    """Each shop's target (food sets to hand out) is set on its own -- no transfer, no fixed event total.

    Admin can also edit name / zone / map label here; Staff-WD edits targets only.
    """
    if not can_adjust_targets(request.user):
        return forbidden(request, "เฉพาะ Admin และ Staff-WD ตั้งเป้าร้านได้")
    is_admin = role_of(request.user) == ADMIN
    kind = Shop.WATER_POINT if request.GET.get("kind") == Shop.WATER_POINT else Shop.FOOD
    if kind == Shop.WATER_POINT and not is_admin:
        return forbidden(request, "จุดแจกน้ำไม่มีเป้า — แก้ชื่อ/โซนได้เฉพาะ Admin")
    shops = list(Shop.objects.filter(kind=kind).order_by("code"))
    if request.method == "POST":
        changes, bad = [], []
        with transaction.atomic():
            for sh in shops:
                before = (sh.target_qty, sh.name, sh.zone, sh.map_label)
                try:
                    if kind == Shop.FOOD and f"t_{sh.id}" in request.POST:
                        sh.target_qty = _int_or_none(request.POST[f"t_{sh.id}"])
                except ValueError:
                    bad.append(sh.code)
                    continue
                if is_admin:
                    sh.name = request.POST.get(f"n_{sh.id}", sh.name).strip()[:120] or sh.name
                    sh.zone = request.POST.get(f"z_{sh.id}", sh.zone).strip()[:40]
                    sh.map_label = request.POST.get(f"l_{sh.id}", sh.map_label).strip()[:16]
                after = (sh.target_qty, sh.name, sh.zone, sh.map_label)
                if after == before:
                    continue
                sh.save(update_fields=["target_qty", "name", "zone", "map_label"])
                if before[0] != after[0]:
                    log(request.user.username, "TARGET_SET", sh.code, f"เป้า {before[0] if before[0] is not None else '—'} → "
                                                                      f"{after[0] if after[0] is not None else '—'}")
                if before[1:] != after[1:]:
                    log(request.user.username, "SHOP_SET", sh.code, f"ชื่อ {after[1]} · โซน {after[2]} · label {after[3] or '—'}")
                changes.append(sh.code)
        if bad:
            messages.error(request, "เป้าต้องเป็นจำนวนเต็มตั้งแต่ 0 ขึ้นไป — ไม่บันทึก: " + ", ".join(bad))
        if changes:
            messages.success(request, f"บันทึก {len(changes)} ร้าน: " + ", ".join(changes[:15]) + (" …" if len(changes) > 15 else ""))
        elif not bad:
            messages.info(request, "ไม่มีอะไรเปลี่ยน")
        return redirect(request.get_full_path())
    rows = {r["id"]: r for r in stats.shop_rows(kind)}
    return render(request, "console/staff_allocate.html", {
        "nav": "allocate", "kind": kind, "is_admin": is_admin,
        "shops": [(sh, rows.get(sh.id, {})) for sh in shops],
        "total": sum(sh.target_qty or 0 for sh in shops if sh.is_food),
        "coupons": stats.coupon_total(Coupon.WATER if kind == Shop.WATER_POINT else Coupon.FOOD),
        "zones": sorted({sh.zone for sh in shops if sh.zone}),
        "history": AuditLog.objects.filter(action__in=SHOP_SETTING_ACTIONS)[:40]})


# ------------------------------------------------------------------ reports
@monitor_roles
def reports(request):
    return render(request, "console/staff_reports.html", {"nav": "reports",
                                                          "shops": Shop.objects.order_by("kind", "code")})


@monitor_roles
def report_file(request, fmt):
    """Summary of every shop + per-shop detail (sets per hour, per device): pdf / xlsx; csv = summary only."""
    if fmt not in ("csv", "pdf", "xlsx"):
        return HttpResponse(status=404)
    code = request.GET.get("shop", "")
    if code:
        sh = Shop.objects.filter(code=code).first()
        kind = sh.kind if sh else Shop.FOOD
    else:
        kind = Shop.WATER_POINT if request.GET.get("kind") == Shop.WATER_POINT else Shop.FOOD
    rep = report_svc.build(kind, code)
    stamp = timezone.localtime().strftime("%Y%m%d_%H%M")
    name = f"report_{code or ('food' if kind == Shop.FOOD else 'water')}_{stamp}"
    log(request.user.username, "EXPORT_REPORT", code or kind, fmt)
    if fmt == "csv":
        cols = report_svc.summary_cols(rep)
        rows = rep["rows"] + ([] if code else [rep["total"]])
        th = [{c[1]: ("" if r.get(c[0]) is None else r[c[0]]) for c in cols} for r in rows]
        resp = HttpResponse(write_csv(th, [c[1] for c in cols]), content_type="text/csv; charset=utf-8")
    elif fmt == "xlsx":
        resp = HttpResponse(report_svc.xlsx(rep),
                            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    else:
        resp = HttpResponse(report_svc.pdf(rep), content_type="application/pdf")
    resp["Content-Disposition"] = f'attachment; filename="{name}.{fmt}"'
    return resp


# ------------------------------------------------------------------ backfill ("เก็บตก")
BACKFILL_MAX = 500


def _backfill_time(raw, s):
    """HH:MM on the event day -> datetime (None = bad input)."""
    try:
        hm = datetime.strptime((raw or "").strip(), "%H:%M").time()
    except ValueError:
        return None
    day = timezone.localtime(s.scan_open_at).date()
    return timezone.make_aware(datetime.combine(day, hm), timezone.get_current_timezone())


def _backfill_lines(text):
    out, seen = [], set()
    for line in (text or "").splitlines():
        v = line.strip()
        if v and v not in seen:
            seen.add(v)
            out.append(v)
    return out


@admin_or_staff
def backfill(request):
    """Paper coupons a shop / water point kept while its phone could not record them (network down,
    queue lost, phone broken): entered here, counted for that shop at the time given, tagged BACKFILL.
    Same rules as a scan: a coupon already used anywhere is DUPLICATE and not counted."""
    s = EventSetting.get()
    now = timezone.localtime(min(max(timezone.now(), s.scan_open_at), s.scan_close_at))
    ctx = {"nav": "backfill", "places": Shop.objects.order_by("kind", "code"), "code": request.POST.get("shop", ""),
           "hm": request.POST.get("hm") or f"{now:%H:%M}", "codes": request.POST.get("codes", ""),
           "open": f"{timezone.localtime(s.scan_open_at):%H:%M}", "close": f"{timezone.localtime(s.scan_close_at):%H:%M}",
           "settled": bool(s.settled_at or s.purged_at), "max": BACKFILL_MAX,
           "recent": AuditLog.objects.filter(action="BACKFILL")[:15]}
    if request.method != "POST":
        return render(request, "console/staff_backfill.html", ctx)

    shop = Shop.objects.filter(code=ctx["code"]).first()
    at = _backfill_time(ctx["hm"], s)
    lines = _backfill_lines(ctx["codes"])
    error = None
    if ctx["settled"]:
        error = "ปิดยอดแล้ว — เพิ่มยอดไม่ได้"
    elif not shop:
        error = "เลือกร้าน / จุดก่อน"
    elif not at:
        error = "เวลาไม่ถูกต้อง (ใช้รูปแบบ ชม:นาที เช่น 12:30)"
    elif not (s.scan_open_at <= at <= s.scan_close_at):
        error = f"เวลาต้องอยู่ในช่วงเปิดสแกน {ctx['open']}–{ctx['close']}"
    elif not lines:
        error = "ยังไม่ได้กรอกเลขคูปอง"
    elif len(lines) > BACKFILL_MAX:
        error = f"ครั้งละไม่เกิน {BACKFILL_MAX} ใบ"
    if error:
        messages.error(request, error)
        return render(request, "console/staff_backfill.html", ctx)

    save = request.POST.get("action") == "save"
    rows, seen = [], set()
    for v in lines:
        p = redeem.scan(v, shop, None, at=at, dry=not save, source=Redemption.BACKFILL, guard=False)
        res = p.get("result")
        key = p.get("short") or v
        if not save and res == "OK" and key in seen:
            res, p["title"] = "DUPLICATE", "ซ้ำในรายการนี้"
        seen.add(key)
        rows.append({"input": v, "short": p.get("short") or "—", "result": res, "ok": res == "OK",
                     "title": p.get("title", res), "detail": p.get("detail", "")})
    n_ok = sum(1 for r in rows if r["ok"])
    ctx.update({"rows": rows, "n_ok": n_ok, "n_bad": len(rows) - n_ok, "shop": shop, "saved": save,
                "unit": "ชุด" if shop.is_food else "ขวด"})
    if save:
        log(request.user.username, "BACKFILL", shop.code, f"เก็บตก {n_ok}/{len(rows)} ใบ เวลา {ctx['hm']}")
        messages.success(request, f"บันทึกแล้ว: นับให้ {shop.code} {n_ok} {ctx['unit']} · ไม่นับ {len(rows) - n_ok} ใบ")
        ctx["codes"] = ""
        ctx["recent"] = AuditLog.objects.filter(action="BACKFILL")[:15]
    return render(request, "console/staff_backfill.html", ctx)
