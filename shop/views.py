"""Shop app: food shops (/shop/*) and water points (/water-point/*). Mobile first.

Every query is scoped to request.shop -- the device's own shop/point. There is no parameter that
selects another shop, so there is nothing to tamper with.
"""
import hashlib
import json
import os
import random
from functools import wraps
from pathlib import Path

from django.conf import settings
from django.contrib.staticfiles import finders
from django.db.models import Count, Q
from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render
from django.templatetags.static import static
from django.utils import timezone
from django.views.decorators.http import require_POST

from shop import tokens
from shop.models import Coupon, EventSetting, Redemption, Shop, ShopDevice
from shop.services import access, redeem


def _is_api(request):
    return "/api/" in request.path


def device_required(kind):
    """For /shop/* (kind FOOD) and /water-point/* (kind WATER_POINT)."""
    def deco(view):
        @wraps(view)
        def wrapper(request, *a, **kw):
            dev, problem = access.device_from_request(request, kind)
            if problem in ("none", "revoked"):
                if _is_api(request):
                    return JsonResponse({"error": "เครื่องนี้ยังไม่ได้เข้าร้าน หรือรหัสร้านถูกเปลี่ยนแล้ว",
                                         "code": 401, "relogin": True}, status=401)
                resp = redirect(access.JOIN[kind] + ("?revoked=1" if problem == "revoked" else ""))
                access.clear_device_cookie(resp, kind)
                return resp
            request.device, request.shop = dev, dev.shop
            return view(request, *a, **kw)
        return wrapper
    return deco


# ================================================================== entry points
def landing(request):
    """Root: back into the phone's shop if it is logged in, else how to get in."""
    for kind in (Shop.FOOD, Shop.WATER_POINT):
        dev, problem = access.device_from_request(request, kind)
        if dev and problem is None:
            return redirect(access.HOME[kind])
    return render(request, "shop/shop_landing.html")


def link_login(request, token):
    """The card QR / shared link: log this phone straight into its shop, no typing."""
    shop, err = access.shop_from_login_token(token)
    if err is None and shop.status != Shop.ACTIVE:
        err = "ร้าน/จุดนี้ถูกระงับ — ติดต่อผู้ดูแลระบบ"
    if err:
        return render(request, "shop/shop_link_error.html", {"error": err}, status=403)
    dev = access.device_for_shop(request, shop) or access.new_device(shop)  # scanning again keeps the same device
    resp = redirect(access.HOME[shop.kind])
    access.set_device_cookie(resp, dev)
    return resp


def manifest(request):
    """Lets the phone "Add to Home Screen" the shop app."""
    icon = static("common/icons/shopapp-{}.png")
    return JsonResponse({
        "name": f"แอปร้านค้า · {EventSetting.get().event_name}", "short_name": "แอปร้านค้า", "lang": "th",
        "start_url": "/", "scope": "/", "display": "standalone",
        "background_color": "#FBF6EE", "theme_color": "#C2570C",
        "icons": [{"src": icon.format(n), "sizes": f"{n}x{n}", "type": "image/png", "purpose": "any maskable"}
                  for n in (192, 512)],
    }, content_type="application/manifest+json", json_dumps_params={"ensure_ascii": False})


# Files the app needs with no network: cached when the service worker installs.
SW_STATIC = ["common/app.css", "common/app.js", "common/scanner.js", "common/scan-worker.js",
             "common/vendor/zxing-reader.js", "common/vendor/zxing_reader.wasm", "common/vendor/jsQR.js",
             "common/fonts/IBMPlexSansThai-Regular.ttf", "common/fonts/IBMPlexSansThai-SemiBold.ttf",
             "common/fonts/IBMPlexSansThai-Bold.ttf", "common/icons/shopapp-192.png"]
SW_TEMPLATES = ["sw.js", "mobile_base.html", "shop_home.html", "shop_scan.html", "shop_history.html", "_shop_nav.html"]


def _sw_version():
    """Changes whenever a cached file or app page changes, so phones pick up the new version."""
    h = hashlib.sha1()
    tdir = Path(__file__).resolve().parent / "templates" / "shop"
    for f in [finders.find(x) for x in SW_STATIC] + [str(tdir / t) for t in SW_TEMPLATES]:
        if f:
            st = os.stat(f)
            h.update(f"{f}{st.st_mtime_ns}{st.st_size}".encode())
    return h.hexdigest()[:12]


def service_worker(request):
    """/sw.js at the root, so it covers /shop/ and /water-point/."""
    resp = render(request, "shop/sw.js", {"version": _sw_version(),
                                          "precache": json.dumps([static(x) for x in SW_STATIC])},
                  content_type="application/javascript; charset=utf-8")
    resp["Cache-Control"] = "no-cache"
    resp["Service-Worker-Allowed"] = "/"
    return resp


def _join(request, kind):
    ctx = {"kind": kind, "is_food": kind == Shop.FOOD, "s": request.GET.get("s", ""), "k": request.GET.get("k", ""),
           "revoked": request.GET.get("revoked")}
    if request.method == "POST":
        dev, err = access.join(request.POST.get("s", ""), request.POST.get("k", ""), kind)
        if err:
            ctx.update(error=err, s=request.POST.get("s", ""), k="")
            return render(request, "shop/shop_join.html", ctx)
        resp = redirect(access.HOME[kind])
        access.set_device_cookie(resp, dev)
        return resp
    if ctx["s"]:
        ctx["shop_obj"] = Shop.objects.filter(code=ctx["s"].upper(), kind=kind).first()
    return render(request, "shop/shop_join.html", ctx)


def shop_join(request):
    return _join(request, Shop.FOOD)


def point_join(request):
    return _join(request, Shop.WATER_POINT)


def _leave(request, kind):
    resp = redirect(access.JOIN[kind])
    dev, _ = access.device_from_request(request, kind)
    if dev:
        ShopDevice.objects.filter(pk=dev.pk).update(revoked=True)
    access.clear_device_cookie(resp, kind)
    return resp


@require_POST
def shop_leave(request):
    return _leave(request, Shop.FOOD)


@require_POST
def point_leave(request):
    return _leave(request, Shop.WATER_POINT)


# ================================================================== app pages (shared by shops + points)
def _rkind(shop):
    return Redemption.FOOD if shop.is_food else Redemption.WATER


def _refs(rows):
    shorts = dict(Coupon.objects.filter(pk__in={r.token for r in rows if r.token}).values_list("pk", "short_code"))
    return {r.id: shorts.get(r.token) or (r.token[:4] + "…" if r.token else "—") for r in rows}


def _label(r):
    if r.result == "OK":
        base = "บันทึกแล้ว +1" if r.kind == Redemption.FOOD else "แจกแล้ว 1 ขวด"
    elif r.result == "DUPLICATE":
        base = "ซ้ำ · ไม่นับยอด"
    else:
        base = redeem.MESSAGES.get(r.result, r.result)
    return base if r.source == Redemption.APP else f"{base} · {Redemption.SOURCE_LABELS.get(r.source, r.source)}"


def _rows(shop, n, fmt):
    rows = list(Redemption.objects.filter(shop=shop, kind=_rkind(shop)).select_related("device")
                .order_by("-created_at", "-id")[:n])
    refs = _refs(rows)
    return [{"t": timezone.localtime(r.created_at).strftime(fmt), "result": r.result, "ref": refs[r.id],
             "device": r.device.device_label if r.device else "", "label": _label(r)} for r in rows]


def _summary(shop, device):
    qs = Redemption.objects.filter(shop=shop, kind=_rkind(shop))
    a = qs.aggregate(ok=Count("id", filter=Q(result="OK")), dup=Count("id", filter=Q(result="DUPLICATE")),
                     bad=Count("id", filter=~Q(result="OK")), mine=Count("id", filter=Q(result="OK", device=device)))
    last_ok = qs.filter(result="OK").order_by("-created_at").first()
    online = shop.devices.filter(revoked=False, last_seen_at__gte=timezone.now() - access.ONLINE_WINDOW,
                                 access_code_version=shop.access_code_version).count()
    target = shop.target_qty or 0
    is_open, why = EventSetting.get().is_open()
    return {"shop": {"code": shop.code, "name": shop.name, "zone": shop.zone, "status": shop.status},
            "device": device.device_label, "ok": a["ok"], "dup": a["dup"], "bad": a["bad"], "mine": a["mine"],
            "target": target, "pct": round(a["ok"] * 100 / target) if target else None,
            "remaining": max(0, target - a["ok"]) if target else None,
            "last": timezone.localtime(last_ok.created_at).strftime("%H:%M") if last_ok else None,
            "online": online, "recent": _rows(shop, 12, "%H:%M"), "open": is_open, "closed_reason": why,
            "suspended": shop.status != Shop.ACTIVE}


# Food shops and water points run the same app; only the wording, colour and URL prefix differ.
APP = {
    Shop.FOOD: {"base": "/shop", "unit": "ชุด", "place": "ร้าน", "done": "มอบอาหารแล้ว", "head": "",
                "offline_hint": "มอบอาหารตามดุลยพินิจ",
                "demo": [("ok", "จำลองการสแกน"), ("dup", "ใบที่ใช้แล้ว"), ("other", "คูปองน้ำ")]},
    Shop.WATER_POINT: {"base": "/water-point", "unit": "ขวด", "place": "จุด", "done": "แจกน้ำแล้ว",
                       "head": "#0E7490", "offline_hint": "แจกน้ำตามดุลยพินิจ",
                       "demo": [("ok", "จำลองการสแกน"), ("dup", "ใบที่ใช้แล้ว"), ("other", "คูปองอาหาร")]},
}


def _ctx(request, **extra):
    return {"d": _summary(request.shop, request.device), "app": APP[request.shop.kind], **extra}


def _home(request):
    return render(request, "shop/shop_home.html", _ctx(request))


def _scan_page(request):
    return render(request, "shop/shop_scan.html", _ctx(request))


def _history(request):
    return render(request, "shop/shop_history.html", _ctx(request, rows=_rows(request.shop, 200, "%H:%M:%S")))


def _api_summary(request):
    return JsonResponse(_summary(request.shop, request.device))


def _api_scan(request):
    try:
        body = json.loads(request.body or "{}")
    except ValueError:
        return JsonResponse({"error": "bad json"}, status=400)
    at, source = None, Redemption.APP
    if body.get("queued") and body.get("age") is not None:
        # sent from the offline queue: record it at the time it was really scanned
        at = redeem.queued_at(body.get("age"))
        source = Redemption.QUEUE if at else Redemption.APP
    r = redeem.scan(str(body.get("content", "")), request.shop, request.device,
                    client_ref=str(body.get("ref", ""))[:40], at=at, source=source)
    r["count"] = Redemption.objects.filter(shop=request.shop, kind=_rkind(request.shop), result="OK").count()
    return JsonResponse(r)


def _api_demo(request):
    """DEMO ONLY: hand the phone a coupon to "scan": a fresh one, one already used, or the other kind."""
    if not settings.DEMO_MODE:
        raise Http404
    shop, mode = request.shop, request.GET.get("mode", "ok")
    mine = Coupon.FOOD if shop.is_food else Coupon.WATER
    if mode == "dup":
        t = Redemption.objects.filter(kind=_rkind(shop), result="OK").order_by("?").values_list("token", flat=True).first()
        kind = mine
    else:
        kind = mine if mode == "ok" else (Coupon.WATER if shop.is_food else Coupon.FOOD)
        qs = Coupon.objects.filter(kind=kind, status=Coupon.ACTIVE, uses_left__gt=0)
        n = qs.count()
        t = qs.values_list("token", flat=True)[random.randrange(n)] if n else None
    if not t:
        return JsonResponse({"content": "", "error": "ไม่มีคูปองแบบนี้ในตอนนี้"})
    return JsonResponse({"content": tokens.qr_content(tokens.KIND_FOOD if kind == Coupon.FOOD else tokens.KIND_WATER, t)})


def _bind(kind, fn, post=False):
    view = device_required(kind)(fn)
    return require_POST(view) if post else view


shop_home, point_home = _bind(Shop.FOOD, _home), _bind(Shop.WATER_POINT, _home)
shop_scan, point_scan = _bind(Shop.FOOD, _scan_page), _bind(Shop.WATER_POINT, _scan_page)
shop_history, point_history = _bind(Shop.FOOD, _history), _bind(Shop.WATER_POINT, _history)
shop_api_summary, point_api_summary = _bind(Shop.FOOD, _api_summary), _bind(Shop.WATER_POINT, _api_summary)
shop_api_scan, point_api_scan = _bind(Shop.FOOD, _api_scan, True), _bind(Shop.WATER_POINT, _api_scan, True)
shop_api_demo, point_api_demo = _bind(Shop.FOOD, _api_demo), _bind(Shop.WATER_POINT, _api_demo)
