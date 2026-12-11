"""Site map: Admin uploads the site photo and places each shop / water point on it; everyone logged in
watches it live.

Positions are stored as fractions (0..1) of the image's width / height, so they stay put whatever size
the map is drawn at. The image lives in the database (SiteMap) and is served only to logged-in staff.
"""
import io
import json
from urllib.parse import quote

from django.contrib import messages
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from console.models import SiteMap, log
from console.perms import admin_only, monitor_roles
from console.services import stats
from shop.context import clock
from shop.models import Shop

MAX_UPLOAD = 15 * 1024 * 1024


def _map():
    return SiteMap.objects.filter(pk=1).defer("image").first()


@monitor_roles
def map_image(request):
    m = SiteMap.objects.filter(pk=1).first()
    if not m:
        raise Http404
    resp = HttpResponse(bytes(m.image), content_type="image/jpeg")
    resp["Cache-Control"] = "private, max-age=86400"  # URL carries ?v=<updated>, so a new upload busts it
    return resp


# shown until an Admin uploads the site photo
BLANK_W, BLANK_H = 1000, 625
BLANK = "data:image/svg+xml," + quote(
    f'<svg xmlns="http://www.w3.org/2000/svg" width="{BLANK_W}" height="{BLANK_H}"><rect width="100%" height="100%" '
    f'fill="#F3EFEA"/><text x="50%" y="50%" text-anchor="middle" font-family="sans-serif" font-size="28" '
    f'fill="#9A8F86">ยังไม่มีรูปแผนที่ — Admin อัปโหลดที่หน้า วางจุดร้าน</text></svg>')


def _ctx(nav):
    m = _map()
    if not m:
        return {"nav": nav, "has_map": False, "map_src": BLANK, "map_w": BLANK_W, "map_h": BLANK_H}
    return {"nav": nav, "has_map": True, "map_src": f"/staff/map.jpg?v={int(m.updated_at.timestamp())}",
            "map_w": m.width, "map_h": m.height}


@monitor_roles
def map_monitor(request):
    return render(request, "console/map_monitor.html", dict(_ctx("monitor"), tab="map"))


@monitor_roles
def api_map(request):
    """Light payload for the live map: every shop + point with its position and progress."""
    keep = ("code", "name", "zone", "status", "target", "ok", "dup", "pct", "last", "online", "devices", "flags",
            "flag_labels", "map_x", "map_y", "map_label", "contact_min")
    food = [{k: r[k] for k in keep} for r in stats.shop_rows(Shop.FOOD)]
    water = [{k: r[k] for k in keep} for r in stats.shop_rows(Shop.WATER_POINT)]
    target = sum(r["target"] for r in food)
    ok = sum(r["ok"] for r in food)
    return JsonResponse({"clock": clock(), "food": food, "water": water,
                         "kpi": {"ok": ok, "target": target, "pct": round(ok * 100 / target, 1) if target else 0,
                                 "placed": sum(1 for r in food if r["map_x"] is not None), "shops": len(food),
                                 "placed_water": sum(1 for r in water if r["map_x"] is not None), "points": len(water)}})


# ------------------------------------------------------------------ Admin: upload the map, place shops
@admin_only
def admin_map(request):
    if request.method == "POST":
        if request.POST.get("action") == "reset_image":
            SiteMap.objects.filter(pk=1).delete()
            log(request.user.username, "MAP_IMAGE", "-", "ลบรูปแผนที่")
            messages.info(request, "ลบรูปแผนที่แล้ว · ตำแหน่งร้านเดิมยังอยู่ (เป็นสัดส่วนของรูป)")
            return redirect("/console/map/")
        f = request.FILES.get("image")
        try:
            if not f:
                raise ValueError("เลือกไฟล์รูปก่อน")
            if f.size > MAX_UPLOAD:
                raise ValueError("ไฟล์ใหญ่เกิน 15 MB")
            from PIL import Image, UnidentifiedImageError
            try:
                with Image.open(io.BytesIO(f.read())) as im:
                    im = im.convert("RGB")
                    if max(im.size) > 4000:
                        im.thumbnail((4000, 4000))
                    buf = io.BytesIO()
                    im.save(buf, "JPEG", quality=88, optimize=True, progressive=True)
                    size = im.size
            except (UnidentifiedImageError, OSError):
                raise ValueError("ไฟล์นี้ไม่ใช่รูปภาพ (รองรับ PNG / JPG)")
            SiteMap.objects.update_or_create(pk=1, defaults={"image": buf.getvalue(), "width": size[0], "height": size[1]})
            log(request.user.username, "MAP_IMAGE", f.name[:100], f"{size[0]}×{size[1]}")
            messages.success(request, f"เปลี่ยนรูปแผนที่แล้ว ({size[0]}×{size[1]}) · ตรวจตำแหน่งร้านอีกครั้ง ถ้ารูปใหม่ไม่ใช่มุมเดิม")
        except ValueError as e:
            messages.error(request, f"ไม่สำเร็จ: {e}")
        return redirect("/console/map/")
    shops = [{"code": s.code, "name": s.name, "zone": s.zone, "kind": s.kind, "x": s.map_x, "y": s.map_y,
              "label": s.map_label} for s in Shop.objects.order_by("kind", "code")]
    return render(request, "console/admin_map.html", dict(_ctx("shops"), shops_json=json.dumps(shops, ensure_ascii=False)))


def _frac(v):
    v = float(v)
    if not 0 <= v <= 1:
        raise ValueError
    return round(v, 5)


@admin_only
@require_POST
def admin_map_api(request):
    """{code, x, y} place / move · {code, label} rename · {code, remove: true} take off the map."""
    try:
        body = json.loads(request.body or "{}")
    except ValueError:
        return JsonResponse({"error": "bad json"}, status=400)
    sh = Shop.objects.filter(code=str(body.get("code", "")).upper()).first()
    if not sh:
        return JsonResponse({"error": "ไม่พบร้าน"}, status=404)
    fields = []
    try:
        if body.get("remove"):
            sh.map_x = sh.map_y = None
            fields += ["map_x", "map_y"]
            log(request.user.username, "MAP_PLACE", sh.code, "เอาออกจากแผนที่")
        if "x" in body and "y" in body:
            moved = sh.map_x is not None
            sh.map_x, sh.map_y = _frac(body["x"]), _frac(body["y"])
            fields += ["map_x", "map_y"]
            if not moved:  # only the first placement goes to the audit log: dragging would flood it
                log(request.user.username, "MAP_PLACE", sh.code, f"วางที่ {sh.map_x:.3f}, {sh.map_y:.3f}")
        if "label" in body:
            sh.map_label = str(body["label"]).strip()[:16]
            fields.append("map_label")
    except (TypeError, ValueError):
        return JsonResponse({"error": "ตำแหน่งต้องอยู่ในรูป (0–1)"}, status=400)
    if fields:
        sh.save(update_fields=sorted(set(fields)))
    return JsonResponse({"ok": True, "code": sh.code, "x": sh.map_x, "y": sh.map_y, "label": sh.map_label})
