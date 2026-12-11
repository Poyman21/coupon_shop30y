"""Aggregates for the staff dashboard.

PRIVACY: every function returns totals (per shop, per point, per hour). Nothing resolves to a person.
"""
from collections import defaultdict
from datetime import timedelta

from django.db.models import Count, Max, Q, Sum
from django.db.models.functions import TruncHour
from django.utils import timezone

from shop.models import Coupon, EventSetting, Redemption, Shop, ShopDevice
from shop.services.access import ONLINE_WINDOW

IDLE_MIN = 30
DUP_ALERT = 0.05


def clock():
    t = timezone.localtime()
    return {"hm": f"{t:%H:%M}", "iso": t.isoformat()}


def _hourly(qs, s):
    tz = timezone.get_current_timezone()
    rows = {timezone.localtime(k).replace(minute=0, second=0, microsecond=0): v for k, v in
            qs.annotate(h=TruncHour("created_at", tzinfo=tz)).values("h").annotate(n=Count("id")).values_list("h", "n")
            if k}
    o, c = timezone.localtime(s.scan_open_at), timezone.localtime(s.scan_close_at)
    out, h = [], o.replace(minute=0, second=0, microsecond=0)
    while h < c and len(out) < 48:
        out.append({"label": f"{h:%H}:00", "value": rows.get(h, 0), "title": f"{h:%H}:00–{h:%H}:59"})
        h += timedelta(hours=1)
    return out


def shop_rows(kind):
    s = EventSetting.get()
    now = timezone.now()
    rk = Redemption.FOOD if kind == Shop.FOOD else Redemption.WATER
    agg = {r["shop_id"]: r for r in Redemption.objects.filter(kind=rk).values("shop_id").annotate(
        ok=Count("id", filter=Q(result="OK")), dup=Count("id", filter=Q(result="DUPLICATE")),
        bad=Count("id", filter=~Q(result__in=["OK", "DUPLICATE"])), last=Max("created_at", filter=Q(result="OK")))}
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
                    "online": online.get(sh.id, 0), "devices": devices.get(sh.id, 0), "contact_min": gone,
                    "flags": [f[0] for f in flags], "flag_labels": [f[1] for f in flags]})
    return out


def coupon_total(kind):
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
    }
