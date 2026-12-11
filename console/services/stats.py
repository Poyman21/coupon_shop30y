"""Aggregates for dashboards / monitors / settlement / reports.

PRIVACY: every function returns totals (per shop, per point, per hour). Nothing resolves to a person.
"""
from collections import defaultdict
from datetime import timedelta

from django.db.models import Count, Max, Q, Sum
from django.db.models.functions import TruncHour
from django.utils import timezone

from shop.context import clock
from shop.models import Coupon, EventSetting, Redemption, Shop, ShopDevice
from shop.services.access import ONLINE_WINDOW

IDLE_MIN = 30
DUP_ALERT = 0.05


def _hours(s):
    o, c = timezone.localtime(s.scan_open_at), timezone.localtime(s.scan_close_at)
    out, h = [], o.replace(minute=0, second=0, microsecond=0)
    while h < c and len(out) < 48:
        out.append(h)
        h += timedelta(hours=1)
    return out


def _hourly(qs, s):
    tz = timezone.get_current_timezone()
    rows = {timezone.localtime(k).replace(minute=0, second=0, microsecond=0): v for k, v in
            qs.annotate(h=TruncHour("created_at", tzinfo=tz)).values("h").annotate(n=Count("id")).values_list("h", "n")
            if k}
    return [{"label": f"{h:%H}:00", "value": rows.get(h, 0), "title": f"{h:%H}:00–{h:%H}:59"} for h in _hours(s)]


def shop_rows(kind=Shop.FOOD):
    s = EventSetting.get()
    now = timezone.now()
    rk = Redemption.FOOD if kind == Shop.FOOD else Redemption.WATER
    agg = {r["shop_id"]: r for r in Redemption.objects.filter(kind=rk).values("shop_id").annotate(
        ok=Count("id", filter=Q(result="OK")), dup=Count("id", filter=Q(result="DUPLICATE")),
        bad=Count("id", filter=~Q(result__in=["OK", "DUPLICATE"])), last=Max("created_at", filter=Q(result="OK")),
        used=Count("device", filter=Q(result="OK"), distinct=True))}
    live = ShopDevice.objects.filter(revoked=False)
    online = dict(live.filter(last_seen_at__gte=now - ONLINE_WINDOW).values("shop_id").annotate(n=Count("id"))
                  .values_list("shop_id", "n"))
    devices = dict(live.values("shop_id").annotate(n=Count("id")).values_list("shop_id", "n"))
    contact = dict(live.values("shop_id").annotate(t=Max("last_seen_at")).values_list("shop_id", "t"))
    watch = s.offline_alert_min and s.is_open(now)[0]  # only while shops are expected to be scanning
    alert_after = timedelta(minutes=s.offline_alert_min or 0)
    out = []
    for sh in Shop.objects.filter(kind=kind):
        a = agg.get(sh.id, {})
        ok, dup = a.get("ok", 0), a.get("dup", 0)
        target = sh.target_qty or 0
        last = a.get("last")
        flags = []
        if sh.status != Shop.ACTIVE:
            flags.append(("suspended", "⏸ ระงับ"))
        if ok == 0:
            flags.append(("not_started", "🔴 ยังไม่เริ่ม"))
        elif target and ok > target:
            flags.append(("over", "⚠️ เกินเป้า"))
        elif target and ok >= target:
            flags.append(("done", "🟢 ครบเป้า"))
        elif last and now - last > timedelta(minutes=IDLE_MIN):
            flags.append(("idle", f"🟠 ไม่มีสแกน {int((now - last).total_seconds() // 60)} นาที"))
        seen = contact.get(sh.id)
        gone = int((now - seen).total_seconds() // 60) if seen else None
        if watch and sh.status == Shop.ACTIVE:
            if seen is None:
                if now - s.scan_open_at > alert_after:
                    flags.append(("no_device", "📵 ยังไม่มีเครื่องเข้าระบบ"))
            elif now - seen > alert_after:
                flags.append(("lost", f"📵 ขาดการติดต่อ {gone} นาที"))
        if ok + dup >= 10 and dup / (ok + dup) > DUP_ALERT:
            flags.append(("dup", f"⚠️ สแกนซ้ำ {round(dup * 100 / (ok + dup))}%"))
        out.append({"id": sh.id, "code": sh.code, "name": sh.name, "zone": sh.zone, "status": sh.status,
                    "target": target, "ok": ok, "dup": dup, "bad": a.get("bad", 0),
                    "pct": round(ok * 100 / target, 1) if target else None,
                    "remaining": max(0, target - ok) if target else None,
                    "last": timezone.localtime(last).strftime("%H:%M") if last else None,
                    "last_at": timezone.localtime(last).strftime("%d/%m/%Y %H:%M:%S") if last else None,
                    "idle_min": int((now - last).total_seconds() // 60) if last else None,
                    "online": online.get(sh.id, 0), "devices": devices.get(sh.id, 0),
                    "used": a.get("used", 0),  # devices that have scanned at least one coupon OK
                    "contact": timezone.localtime(seen).strftime("%H:%M") if seen else None, "contact_min": gone,
                    "flags": [f[0] for f in flags], "flag_labels": [f[1] for f in flags],
                    "map_x": sh.map_x, "map_y": sh.map_y, "map_label": sh.map_label})
    return out


def coupon_total(kind):
    """Usable paper coupons of one kind (food / water)."""
    return Coupon.objects.filter(kind=kind, status=Coupon.ACTIVE).aggregate(n=Sum("max_uses"))["n"] or 0


def _zones(shops):
    z = defaultdict(lambda: {"ok": 0, "target": 0, "shops": 0})
    for r in shops:
        z[r["zone"]]["ok"] += r["ok"]
        z[r["zone"]]["target"] += r["target"]
        z[r["zone"]]["shops"] += 1
    return [{"zone": k, **v, "pct": round(v["ok"] * 100 / v["target"], 1) if v["target"] else 0}
            for k, v in sorted(z.items())]


def food_summary():
    s = EventSetting.get()
    shops = shop_rows(Shop.FOOD)
    total = coupon_total(Coupon.FOOD)
    ok = sum(r["ok"] for r in shops)
    dup = sum(r["dup"] for r in shops)
    with_target = [r for r in shops if r["target"]]
    slow = sorted([r for r in with_target if r["ok"] < r["target"] and r["status"] == Shop.ACTIVE],
                  key=lambda r: (r["pct"], r["code"]))[:10]
    return {
        "clock": clock(), "settled": bool(s.settled_at),
        "kpi": {"delivered": ok, "total": total, "pct": round(ok * 100 / total, 1) if total else 0,
                "target_total": sum(r["target"] for r in shops), "shops": len(shops),
                "done": sum(1 for r in with_target if r["ok"] >= r["target"]),
                "not_started": sum(1 for r in shops if r["ok"] == 0), "dup": dup,
                "dup_pct": round(dup * 100 / (ok + dup), 1) if ok + dup else 0,
                "online": sum(r["online"] for r in shops)},
        "shops": shops,
        "hourly": _hourly(Redemption.objects.filter(kind=Redemption.FOOD, result="OK"), s),
        "slowest": slow,
        "zones": _zones(shops),
    }


def water_summary():
    """Water dashboard: paper water coupons (1 coupon = 1 bottle) handed out at the water points."""
    s = EventSetting.get()
    points = shop_rows(Shop.WATER_POINT)
    total = coupon_total(Coupon.WATER)
    ok = sum(r["ok"] for r in points)
    dup = sum(r["dup"] for r in points)
    wrong = Redemption.objects.filter(kind=Redemption.WATER, result__in=["WRONG_TYPE", "INVALID", "EXPIRED"]).count()
    return {
        "clock": clock(), "settled": bool(s.settled_at),
        "kpi": {"coupons": total, "used": ok, "used_pct": round(ok * 100 / total, 1) if total else 0,
                "left": max(0, total - ok), "dup": dup, "dup_pct": round(dup * 100 / (ok + dup), 1) if ok + dup else 0,
                "wrong": wrong, "points": len(points), "points_on": sum(1 for p in points if p["online"]),
                "online": sum(p["online"] for p in points)},
        "points": points,
        "hourly": _hourly(Redemption.objects.filter(kind=Redemption.WATER, result="OK"), s),
        "points_hourly": _points_hourly(s),
    }


def _points_hourly(s):
    tz = timezone.get_current_timezone()
    rows = (Redemption.objects.filter(kind=Redemption.WATER, result="OK")
            .annotate(h=TruncHour("created_at", tzinfo=tz)).values("shop__code", "h").annotate(n=Count("id")))
    hours = _hours(s)
    grid = defaultdict(lambda: [0] * len(hours))
    idx = {h: i for i, h in enumerate(hours)}
    for r in rows:
        h = timezone.localtime(r["h"]).replace(minute=0, second=0, microsecond=0) if r["h"] else None
        if h in idx:
            grid[r["shop__code"]][idx[h]] += r["n"]
    return {"hours": [f"{h:%H}" for h in hours], "rows": dict(grid)}


def shop_detail(shop, recent=20):
    s = EventSetting.get()
    me = next(r for r in shop_rows(shop.kind) if r["id"] == shop.id)
    rk = Redemption.FOOD if shop.is_food else Redemption.WATER
    qs = Redemption.objects.filter(shop=shop, kind=rk)
    last = [{"t": timezone.localtime(r.created_at).strftime("%H:%M:%S"), "token": (r.token[:4] + "…") if r.token else "—",
             "result": r.result, "device": r.device.device_label if r.device else "—",
             "source": Redemption.SOURCE_LABELS.get(r.source, r.source)}
            for r in qs.select_related("device").order_by("-created_at", "-id")[:recent]]
    per_dev = dict(qs.filter(result="OK").values("device_id").annotate(n=Count("id")).values_list("device_id", "n"))
    devs = [d for d in shop.devices.order_by("id") if not d.revoked or per_dev.get(d.id)]
    now = timezone.now()
    return {"shop": me, "hourly": _hourly(qs.filter(result="OK"), s), "recent": last,
            "devices": [{"label": d.device_label, "revoked": d.revoked, "ok": per_dev.get(d.id, 0),
                         "online": not d.revoked and now - d.last_seen_at < ONLINE_WINDOW,
                         "last_seen": timezone.localtime(d.last_seen_at).strftime("%H:%M")}
                        for d in devs],
            "clock": clock()}


def settlement_rows():
    """Quantity delivered per shop / point (OK scans). No money: Finance prices it from these counts."""
    return [{"shop_code": r["code"], "shop_name": r["name"], "zone": r["zone"], "kind": kind, "qty": r["ok"],
             "target_qty": r["target"] or None, "pct": r["pct"], "last_at": r["last_at"]}
            for kind in (Shop.FOOD, Shop.WATER_POINT) for r in shop_rows(kind)]
