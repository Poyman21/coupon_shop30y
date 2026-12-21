"""Admin pages (/console/*): coupons, CSV import, shops + cards, users, settings, export, purge,
test scan, audit log. Plus the settlement pages shared with Staff-WD."""
import json
import secrets
from datetime import datetime

import pyotp
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.db.models import Count, Max, Min, Q, Sum
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from console.models import AuditLog, ImportJob, PurgeReport, StaffProfile, log
from console.perms import ADMIN, ROLE_LABELS, STAFF, admin_only, admin_or_staff, stored_role
from console.services import closing, importer, qr, shops as shop_svc, stats
from console.services.csvfile import iso, read_csv, write_csv
from shop import tokens
from shop.models import Coupon, EventSetting, Redemption, Shop, ShopDevice
from shop.services import access, redeem


def _u(request):
    return request.user.username


def _origin(request):
    return request.build_absolute_uri("/").rstrip("/")


def _parse_local(s):
    dt = datetime.fromisoformat(s)
    return timezone.make_aware(dt, timezone.get_current_timezone()) if timezone.is_naive(dt) else dt


def _local_input(dt):
    return timezone.localtime(dt).strftime("%Y-%m-%dT%H:%M") if dt else ""


def _csv_response(data, name):
    resp = HttpResponse(data, content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="{name}"'
    return resp


# =============================================================== uploads
# upload kind -> the page it belongs to
_BACK = {"FOOD": "/console/food/", "WATER_COUPON": "/console/water/"}


@admin_only
@require_POST
def import_upload(request):
    kind = request.POST.get("kind")
    if kind not in _BACK:
        return redirect("/console/food/")
    f, m = request.FILES.get("file"), request.FILES.get("manifest")
    if not f:
        messages.error(request, "เลือกไฟล์ CSV ก่อน")
        return redirect(_BACK[kind])
    job = importer.stage(kind, f.name, f.read(), m.read() if m else None, _u(request))
    return redirect(f"/console/import/{job.id}/")


@admin_only
def import_review(request, job_id):
    job = get_object_or_404(ImportJob, pk=job_id)
    back = _BACK.get(job.kind, "/console/food/")
    if request.method == "POST" and job.status == "DRY_RUN":
        if request.POST.get("action") == "confirm":
            try:
                c, u, v = importer.apply(job, _u(request), void_missing=request.POST.get("void_missing") == "1")
                messages.success(request, f"นำเข้าแล้ว · เพิ่ม {c:,} · ปรับ {u:,} · ยกเลิก {v:,}")
            except ValueError as e:
                messages.error(request, f"นำเข้าไม่สำเร็จ: {e}")
            return redirect(back)
        importer.cancel(job, _u(request))
        messages.info(request, "ยกเลิกการนำเข้า")
        return redirect(back)
    preview = []
    if job.status == "DRY_RUN" and job.data:
        headers, rows = read_csv(bytes(job.data))
        preview = [[r.get(h, "") for h in headers] for r in rows[:6]]
    return render(request, "console/admin_import.html", {"nav": "food" if job.kind == "FOOD" else "water", "job": job,
                                                         "s": job.summary, "preview": preview, "back": back})


# =============================================================== coupons (food / water)
@admin_only
def admin_food(request):
    return _coupon_page(request, Coupon.FOOD)


@admin_only
def admin_water(request):
    return _coupon_page(request, Coupon.WATER)


def _coupon_page(request, ckind):
    """Admin page for one kind of paper coupon (food / water): batches, upload, look-up."""
    file_kind = "FOOD" if ckind == Coupon.FOOD else "WATER_COUPON"
    batches = list(Coupon.objects.filter(kind=ckind).values("batch_id")
                   .annotate(n=Count("pk"), active=Count("pk", filter=Q(status=Coupon.ACTIVE)),
                             rights=Sum("max_uses", filter=Q(status=Coupon.ACTIVE)),
                             left=Sum("uses_left", filter=Q(status=Coupon.ACTIVE)),
                             vf=Min("valid_from"), vt=Max("valid_to")).order_by("batch_id"))
    for b in batches:
        b["used"] = (b["rights"] or 0) - (b["left"] or 0)
        b["void"] = b["n"] - b["active"]
    q = tokens.normalize_code(request.GET.get("q", ""))
    found, history = None, []
    if len(q) >= 8:
        found = Coupon.objects.filter(Q(short_code=f"{q[:4]}-{q[4:8]}") | Q(token=q), kind=ckind).first()
        if found:
            history = Redemption.objects.filter(token=found.token).select_related("shop", "device").order_by("created_at")
    water = ckind == Coupon.WATER
    return render(request, "console/admin_food.html", {
        "nav": "water" if water else "food", "water": water, "ckind": ckind, "kind": file_kind, "batches": batches,
        "q": request.GET.get("q", ""), "found": found, "history": history,
        "jobs": ImportJob.objects.filter(kind=file_kind)[:6], "cols": ",".join(importer.COUPON_COLUMNS),
        "page": "/console/water/" if water else "/console/food/"})


@admin_only
@require_POST
def admin_food_void(request):
    """Void one coupon or a whole batch -- food or water (the coupon itself says which)."""
    if request.POST.get("token"):
        c = Coupon.objects.filter(pk=request.POST["token"]).first()
        n = Coupon.objects.filter(pk=request.POST["token"]).update(status=Coupon.VOID)
        water = bool(c and c.kind == Coupon.WATER)
        log(_u(request), "VOID_TOKEN", request.POST["token"][:4] + "…", "คูปองน้ำดื่ม" if water else "คูปองอาหาร")
        messages.warning(request, f"ยกเลิกคูปอง {n} ใบ")
        return redirect(f"/console/{'water' if water else 'food'}/?q={request.POST.get('q', '')}")
    b = request.POST.get("batch_id", "")
    water = Coupon.objects.filter(batch_id=b, kind=Coupon.WATER).exists()
    n = Coupon.objects.filter(batch_id=b).update(status=Coupon.VOID)
    log(_u(request), "VOID_BATCH", b, f"{n:,} ใบ")
    messages.warning(request, f"ยกเลิกทั้ง batch {b} ({n:,} ใบ)")
    return redirect("/console/water/" if water else "/console/food/")


@admin_only
@require_POST
def admin_coupon_restore(request):
    """Undo a void and/or hand the uses back to one coupon -- e.g. after it was scanned in a test round.
    Every restore is audit-logged; in the live event a refilled coupon can be spent twice."""
    c = Coupon.objects.filter(pk=request.POST.get("token", "")).first()
    if not c:
        messages.error(request, "ไม่พบคูปอง")
        return redirect("/console/food/")
    c.status = Coupon.ACTIVE
    c.uses_left = c.max_uses
    c.save(update_fields=["status", "uses_left"])
    water = c.kind == Coupon.WATER
    log(_u(request), "RESTORE_TOKEN", c.token[:4] + "…",
        f"{c.short_code} คืนสถานะ + สิทธิ์ {c.max_uses} · " + ("คูปองน้ำดื่ม" if water else "คูปองอาหาร"))
    messages.success(request, f"กู้คูปอง {c.short_code} แล้ว · สถานะใช้งาน + สิทธิ์เต็ม {c.max_uses}")
    return redirect(f"/console/{'water' if water else 'food'}/?q={request.POST.get('q', '')}")


@admin_only
@require_POST
def admin_coupon_clear_history(request):
    """Delete one coupon's scan records only (test-round cleanup) -- the coupon itself, its uses and
    every other coupon's history stay untouched."""
    c = Coupon.objects.filter(pk=request.POST.get("token", "")).first()
    if not c:
        messages.error(request, "ไม่พบคูปอง")
        return redirect("/console/food/")
    n, _ = Redemption.objects.filter(token=c.token).delete()
    water = c.kind == Coupon.WATER
    log(_u(request), "CLEAR_TOKEN_SCANS", c.token[:4] + "…", f"{c.short_code} ลบประวัติสแกน {n} รายการ")
    messages.warning(request, f"ลบประวัติสแกนของ {c.short_code} แล้ว {n} รายการ · สิทธิ์คูปองไม่เปลี่ยน (กู้สิทธิ์แยกได้ที่ปุ่มกู้คูปอง)")
    return redirect(f"/console/{'water' if water else 'food'}/?q={request.POST.get('q', '')}")


@admin_only
@require_POST
def admin_batch_window(request):
    b = request.POST.get("batch_id", "")
    back = _BACK.get(request.POST.get("kind"), "/console/food/")
    try:
        vf, vt = _parse_local(request.POST["valid_from"]), _parse_local(request.POST["valid_to"])
        if vt <= vf:
            raise ValueError
    except (ValueError, KeyError):
        messages.error(request, "ช่วงเวลาไม่ถูกต้อง")
        return redirect(back)
    n = Coupon.objects.filter(batch_id=b).update(valid_from=vf, valid_to=vt)
    detail = f"{timezone.localtime(vf):%d/%m %H:%M}–{timezone.localtime(vt):%d/%m %H:%M}"
    log(_u(request), "BATCH_RULES", b, detail)
    messages.success(request, f"แก้กติกา batch {b} ({n:,} รายการ) · {detail}")
    return redirect(back)


# =============================================================== shops
@admin_only
def admin_shops(request):
    if request.method == "POST":
        try:
            if request.FILES.get("file"):
                c, u = importer.import_shops(request.FILES["file"].read(), _u(request))
                messages.success(request, f"นำเข้าร้าน/จุด · เพิ่ม {c} · ปรับ {u}")
            else:
                code = request.POST["code"].strip().upper()
                if not code or Shop.objects.filter(code=code).exists():
                    raise ValueError(f"รหัส {code} ว่างหรือมีอยู่แล้ว")
                kind = request.POST.get("kind", Shop.FOOD)
                if kind not in (Shop.FOOD, Shop.WATER_POINT):
                    raise ValueError("ประเภทไม่ถูกต้อง")
                sh = Shop.objects.create(code=code[:10], name=request.POST["name"].strip(),
                                         zone=request.POST.get("zone", "").strip()[:40], kind=kind,
                                         target_qty=int(request.POST["target_qty"]) if request.POST.get("target_qty") else None)
                log(_u(request), "SHOP_ADD", sh.code, sh.name)
                shop_svc.issue(sh, _u(request))
                messages.success(request, f"เพิ่ม {sh.code} แล้ว · ส่งลิงก์ / QR ด้านล่างให้ร้าน")
                return redirect(f"/console/shops/{sh.code}/")
        except (ValueError, KeyError, UnicodeDecodeError) as e:
            messages.error(request, f"ไม่สำเร็จ: {e}")
        return redirect("/console/shops/")
    kind = request.GET.get("kind", "")
    kinds = [kind] if kind in (Shop.FOOD, Shop.WATER_POINT) else [Shop.FOOD, Shop.WATER_POINT]
    rows = [r for k in kinds for r in stats.shop_rows(k)]
    shops = {s.id: s for s in Shop.objects.all()}
    origin = _origin(request)
    for r in rows:
        r["obj"] = shops[r["id"]]
        r["link"] = shop_svc.login_url(r["obj"], origin)  # token link (HMAC, derived -- nothing secret stored)
    return render(request, "console/admin_shops.html", {
        "nav": "shops", "rows": rows, "kind": kind, "origin": origin, "cols": ",".join(importer.SHOP_COLUMNS),
        "total_target": sum(r["target"] for r in rows if r["obj"].is_food)})


@admin_only
def admin_shop(request, code):
    sh = get_object_or_404(Shop, code=code)
    if request.method == "POST":
        act = request.POST.get("action")
        if act == "code":
            shop_svc.issue(sh, _u(request))
            messages.warning(request, f"{sh.code}: ออกรหัส + ลิงก์ใหม่แล้ว — ลิงก์/การ์ดเดิมใช้ไม่ได้ และทุกเครื่องที่ login อยู่หลุดแล้ว")
        elif act == "status":
            sh.status = Shop.SUSPENDED if sh.status == Shop.ACTIVE else Shop.ACTIVE
            sh.save(update_fields=["status"])
            log(_u(request), "SHOP_STATUS", sh.code, sh.status)
            messages.info(request, f"{sh.code}: {'ระงับแล้ว' if sh.status == Shop.SUSPENDED else 'เปิดใช้งาน'}")
        elif act == "revoke":
            ShopDevice.objects.filter(pk=request.POST.get("device"), shop=sh).update(revoked=True)
            log(_u(request), "DEVICE_REVOKE", sh.code, request.POST.get("device"))
            messages.info(request, "ตัดเครื่องออกแล้ว")
        elif act == "edit":
            try:
                sh.name = request.POST["name"].strip() or sh.name
                sh.zone = request.POST.get("zone", "").strip()[:40]
                sh.map_label = request.POST.get("map_label", "").strip()[:16]
                sh.target_qty = int(request.POST["target_qty"]) if request.POST.get("target_qty") else None
                if sh.target_qty is not None and sh.target_qty < 0:
                    raise ValueError
                sh.save()
                log(_u(request), "SHOP_EDIT", sh.code, f"เป้า {sh.target_qty}")
                messages.success(request, "บันทึกแล้ว")
            except ValueError:
                messages.error(request, "ค่าไม่ถูกต้อง")
        return redirect(f"/console/shops/{sh.code}/")
    origin = _origin(request)
    link = shop_svc.login_url(sh, origin)
    return render(request, "console/admin_shop.html", {
        "nav": "shops", "sh": sh, "d": stats.shop_detail(sh), "devices": sh.devices.order_by("-revoked", "id"),
        "link": link, "code": access.pretty_code(access.current_code(sh)),
        "manual_url": shop_svc.manual_url(sh.kind, origin), "qr_svg": qr.svg(link, scale=5) if link else ""})


@admin_only
def admin_cards(request):
    """Shop QR cards as PDF (current links -- nobody is logged out).

    ?code=S001&code=S002 (or ?codes=S001,S002) picks shops · ?kind=FOOD|WATER_POINT · ?layout=4|1
    """
    qs = Shop.objects.all()
    codes = [c.strip().upper() for c in request.GET.getlist("code") + request.GET.get("codes", "").split(",") if c.strip()]
    if codes:
        qs = qs.filter(code__in=codes)
    kind = request.GET.get("kind", "")
    if kind in (Shop.FOOD, Shop.WATER_POINT):
        qs = qs.filter(kind=kind)
    layout = request.GET.get("layout") if request.GET.get("layout") in shop_svc.LAYOUTS else "4"
    shops = shop_svc.issued_shops(_u(request), qs)
    if not shops:
        messages.error(request, "ไม่ได้เลือกร้าน")
        return redirect("/console/shops/")
    log(_u(request), "SHOP_CARDS", f"{len(shops)} แห่ง", f"พิมพ์การ์ด QR ร้าน (รหัสเดิม) · {shop_svc.LAYOUTS[layout]}"
                                                         + (f" · {', '.join(codes[:10])}" if codes else ""))
    name = f"shop-qr-{shops[0].code}.pdf" if len(shops) == 1 else f"shop-qr-cards-{len(shops)}.pdf"
    resp = HttpResponse(shop_svc.cards_pdf(shops, EventSetting.get().event_name, _origin(request), layout),
                        content_type="application/pdf")
    resp["Content-Disposition"] = f'attachment; filename="{name}"'
    return resp


@admin_only
def admin_links_csv(request):
    """Every login link + manual code, e.g. to send to each shop over LINE / Teams."""
    origin = _origin(request)
    rows = [{"code": sh.code, "name": sh.name, "zone": sh.zone, "kind": sh.kind, "login_url": shop_svc.login_url(sh, origin),
             "manual_code": access.pretty_code(access.current_code(sh)), "manual_url": shop_svc.manual_url(sh.kind, origin)}
            for sh in shop_svc.issued_shops(_u(request))]
    log(_u(request), "SHOP_LINKS", f"{len(rows)} แห่ง", "ดาวน์โหลดลิงก์เข้าแอปร้าน")
    return _csv_response(write_csv(rows, ["code", "name", "zone", "kind", "login_url", "manual_code", "manual_url"]),
                         "shop-links.csv")


@admin_only
@require_POST
def admin_rotate_all(request):
    if request.POST.get("confirm") != "1":
        messages.error(request, "ต้องยืนยันก่อน")
        return redirect("/console/shops/")
    n = 0
    for sh in Shop.objects.all():
        access.issue_code(sh)
        n += 1
    log(_u(request), "SHOP_ROTATE_ALL", f"{n} แห่ง", "ออกรหัส + ลิงก์ใหม่ทั้งหมด · ทุกเครื่องหลุด")
    messages.warning(request, f"ออกรหัส + ลิงก์ใหม่ {n} แห่งแล้ว — การ์ด/ลิงก์เดิมใช้ไม่ได้ ทุกเครื่องหลุด · พิมพ์การ์ดใหม่ได้เลย")
    return redirect("/console/shops/")


# =============================================================== users
def _set_role(user, role):
    user.is_superuser = role == ADMIN
    user.is_staff = True
    user.save(update_fields=["is_superuser", "is_staff"])
    if role != ADMIN:
        StaffProfile.objects.update_or_create(user=user, defaults={"role": role})


@admin_only
def admin_users(request):
    User = get_user_model()
    if request.method == "POST":
        act = request.POST.get("action")
        try:
            if act == "create":
                name = request.POST["username"].strip()
                if not name or User.objects.filter(username__iexact=name).exists():
                    raise ValueError("username ว่างหรือซ้ำ")
                role = request.POST.get("role", STAFF)
                if role not in ROLE_LABELS:
                    raise ValueError("role ไม่ถูกต้อง")
                pw = request.POST.get("password") or secrets.token_urlsafe(8)
                _set_role(User.objects.create_user(name, password=pw), role)
                log(_u(request), "USER_CREATE", name, ROLE_LABELS[role])
                messages.success(request, f"สร้างบัญชี {name} · รหัสผ่าน: {pw}")
            else:
                u = get_object_or_404(User, pk=request.POST.get("id"))
                if act == "toggle":
                    if u == request.user:
                        raise ValueError("ปิดบัญชีตัวเองไม่ได้")
                    u.is_active = not u.is_active
                    u.save(update_fields=["is_active"])
                    log(_u(request), "USER_TOGGLE", u.username, "เปิด" if u.is_active else "ปิด")
                    messages.info(request, f"{u.username}: {'เปิดใช้งาน' if u.is_active else 'ปิดบัญชี'}")
                elif act == "reset":
                    pw = secrets.token_urlsafe(8)
                    u.set_password(pw)
                    u.save()
                    log(_u(request), "USER_RESET", u.username)
                    messages.success(request, f"รหัสผ่านใหม่ของ {u.username}: {pw}")
                elif act == "role":
                    role = request.POST.get("role")
                    if role not in ROLE_LABELS:
                        raise ValueError("role ไม่ถูกต้อง")
                    if u == request.user and role != ADMIN:
                        raise ValueError("ลดสิทธิ์บัญชีตัวเองไม่ได้")
                    old = ROLE_LABELS.get(stored_role(u), "—")
                    _set_role(u, role)
                    log(_u(request), "USER_ROLE", u.username, f"{old} → {ROLE_LABELS[role]}")
                    messages.info(request, f"{u.username}: {old} → {ROLE_LABELS[role]}")
                elif act == "mfa_off":
                    StaffProfile.objects.filter(user=u).update(mfa_secret="")
                    log(_u(request), "MFA_OFF", u.username)
        except ValueError as e:
            messages.error(request, str(e))
        return redirect("/console/users/")
    users = list(User.objects.select_related("console").order_by("-is_superuser", "username"))
    for u in users:
        u.role_key = stored_role(u)
        u.mfa_on = bool(getattr(u, "console", None) and u.console.mfa_secret)
    return render(request, "console/admin_users.html", {"nav": "users", "users": users,
                                                        "roles": list(ROLE_LABELS.items())})


@admin_only
def admin_mfa(request):
    u = request.user
    secret = request.session.get("mfa_setup") or pyotp.random_base32()
    request.session["mfa_setup"] = secret
    if request.method == "POST":
        if pyotp.TOTP(secret).verify(request.POST.get("code", "").strip(), valid_window=1):
            StaffProfile.objects.update_or_create(user=u, defaults={"mfa_secret": secret})
            request.session.pop("mfa_setup", None)
            log(u.username, "MFA_ON", u.username)
            messages.success(request, "เปิดใช้ authenticator แล้ว — ครั้งหน้าต้องใส่รหัส 6 หลัก")
            return redirect("/console/users/")
        messages.error(request, "รหัสไม่ถูกต้อง ลองใหม่")
    uri = pyotp.TOTP(secret).provisioning_uri(name=u.username, issuer_name=EventSetting.get().event_name)
    return render(request, "console/admin_mfa.html", {"nav": "users", "secret": secret, "qr_svg": qr.svg(uri, scale=5)})


# =============================================================== settings
@admin_only
def admin_settings(request):
    s = EventSetting.get()
    if request.method == "POST":
        try:
            s.event_name = request.POST["event_name"].strip()[:120] or s.event_name
            s.scan_open_at = _parse_local(request.POST["scan_open_at"])
            s.scan_close_at = _parse_local(request.POST["scan_close_at"])
            if s.scan_close_at <= s.scan_open_at:
                raise ValueError("เวลาปิดต้องหลังเวลาเปิด")
            if "offline_alert_min" in request.POST:
                s.offline_alert_min = min(240, max(0, int(request.POST["offline_alert_min"] or 0)))
            s.save()
            log(_u(request), "SETTINGS", "EventSetting",
                f"สแกน {timezone.localtime(s.scan_open_at):%d/%m %H:%M}–{timezone.localtime(s.scan_close_at):%d/%m %H:%M} · "
                f"แจ้งเตือนขาดการติดต่อ {s.offline_alert_min or 'ปิด'} นาที")
            messages.success(request, "บันทึกการตั้งค่าแล้ว")
        except (ValueError, KeyError) as e:
            messages.error(request, f"ไม่สำเร็จ: {e}")
        return redirect("/console/settings/")
    return render(request, "console/admin_settings.html", {"nav": "settings", "s": s, "open": _local_input(s.scan_open_at),
                                                           "close": _local_input(s.scan_close_at), "scans": Redemption.objects.count()})


@admin_only
@require_POST
def admin_reset_scans(request):
    """Wipe test-round scan data: every Redemption row goes and coupons get their uses back."""
    if request.POST.get("confirm") != "ลบข้อมูล":
        messages.error(request, "พิมพ์ ลบข้อมูล เพื่อยืนยัน")
        return redirect("/console/settings/")
    n, coupons = closing.reset_scans(_u(request))
    messages.warning(request, f"ล้างข้อมูลสแกนแล้ว: ลบประวัติ {n:,} รายการ · คืนสิทธิ์คูปอง {coupons:,} ใบ")
    return redirect("/console/settings/")


# =============================================================== export
@admin_only
def admin_export(request):
    return render(request, "console/admin_export.html", {"nav": "export"})


@admin_only
def admin_export_file(request, what):
    now = timezone.localtime().strftime("%Y%m%d_%H%M")
    if what == "coupons":
        cols = ["token", "short_code", "kind", "max_uses", "uses_left", "status", "batch_id", "valid_from", "valid_to"]
        rows = Coupon.objects.values(*cols)
    elif what == "redemptions":
        cols = ["id", "kind", "token", "shop__code", "device__device_label", "result", "source", "created_at"]
        rows = Redemption.objects.order_by("created_at").values(*cols)
    elif what == "food_scans":
        return _scan_list_response(request, request.GET.get("all") == "1")
    elif what == "water_scans":
        return _scan_list_response(request, request.GET.get("all") == "1", Redemption.WATER)
    elif what == "settlement":
        return _csv_response(closing.settlement_csv(), closing.settlement_name())
    elif what == "audit":
        cols = ["created_at", "actor", "action", "target", "detail"]
        rows = AuditLog.objects.order_by("created_at").values(*cols)
    else:
        return HttpResponse(status=404)
    out = [{k: (iso(timezone.localtime(v)) if hasattr(v, "tzinfo") and v else v) for k, v in r.items()} for r in rows]
    log(_u(request), "EXPORT_RAW", what, f"{len(out):,} แถว")
    return _csv_response(write_csv(out, cols), f"{what}_{now}.csv")


# =============================================================== scan list (every coupon QR scanned)
SCAN_COLS = ["scanned_at", "shop_code", "shop_name", "zone", "coupon_code", "result", "device", "source"]
SCAN_RESULT_TH = {"OK": "ส่งมอบแล้ว", "DUPLICATE": "สแกนซ้ำ", "INVALID": "QR ไม่ถูกต้อง", "EXPIRED": "นอกเวลา",
                  "WRONG_TYPE": "ผิดประเภท", "SHOP_SUSPENDED": "ร้านถูกระงับ"}


def scan_list_rows(include_failed=False, kind=Redemption.FOOD):
    """One row per coupon scan: when, where, which coupon (its printed 8-char code).

    PRIVACY: there is no person to attach -- a coupon code only says "this coupon".
    """
    qs = Redemption.objects.filter(kind=kind).select_related("shop", "device").order_by("created_at", "id")
    if not include_failed:
        qs = qs.filter(result="OK")
    codes = dict(Coupon.objects.values_list("token", "short_code"))
    for r in qs.iterator(chunk_size=2000):
        yield {"scanned_at": timezone.localtime(r.created_at).strftime("%Y-%m-%d %H:%M:%S"),
               "shop_code": r.shop.code, "shop_name": r.shop.name, "zone": r.shop.zone,
               "coupon_code": codes.get(r.token, r.token[:4] + "…" if r.token else ""),
               "result": SCAN_RESULT_TH.get(r.result, r.result), "device": r.device.device_label if r.device else "",
               "source": Redemption.SOURCE_LABELS.get(r.source, r.source)}


def _scan_list_response(request, include_failed, kind=Redemption.FOOD):
    rows = list(scan_list_rows(include_failed, kind))
    water = kind == Redemption.WATER
    log(_u(request), "EXPORT_SCANS", ("น้ำ " if water else "อาหาร ") + ("ทั้งหมด" if include_failed else "ส่งมอบแล้ว"),
        f"{len(rows):,} แถว")
    stamp = timezone.localtime().strftime("%Y%m%d_%H%M")
    stem = "water_scans" if water else "food_scans"
    return _csv_response(write_csv(rows, SCAN_COLS), f"{stem}_{'all_' if include_failed else ''}{stamp}.csv")


@admin_or_staff
def scan_list_csv(request):
    """?all=1 includes failed scans · ?kind=water lists the water points' coupon scans."""
    kind = Redemption.WATER if request.GET.get("kind", "").lower() == "water" else Redemption.FOOD
    return _scan_list_response(request, request.GET.get("all") == "1", kind)


# =============================================================== delivery summary (Admin + Staff-WD)
@admin_or_staff
def settlement(request):
    rows = stats.settlement_rows()
    food = [r for r in rows if r["kind"] == Shop.FOOD]
    water = [r for r in rows if r["kind"] != Shop.FOOD]
    food_qty = sum(r["qty"] for r in food)
    target = sum(r["target_qty"] or 0 for r in food)
    coupons = stats.coupon_total(Coupon.FOOD)
    water_coupons = stats.coupon_total(Coupon.WATER)
    water_qty = sum(r["qty"] for r in water)
    return render(request, "console/settlement.html", {
        "nav": "settlement", "food": food, "water": water,
        "food_qty": food_qty, "food_target": target, "food_pct": round(food_qty * 100 / target, 1) if target else None,
        "water_qty": water_qty, "water_coupons": water_coupons, "water_unused": max(0, water_coupons - water_qty),
        "coupons": coupons, "unused": max(0, coupons - food_qty), "s": EventSetting.get(), "name": closing.settlement_name()})


@admin_or_staff
@require_POST
def settlement_close(request):
    try:
        if request.POST.get("action") == "reopen":
            closing.reopen(_u(request))
            messages.info(request, "เปิดยอดอีกครั้ง — สแกนได้อีก")
        else:
            closing.close(_u(request))
            messages.success(request, "ปิดยอดแล้ว · ล็อกการสแกน · ดาวน์โหลด settlement CSV (ยอดรวมรายร้าน) ได้ที่หน้านี้")
    except ValueError as e:
        messages.error(request, str(e))
    return redirect("/settlement/")


@admin_or_staff
def settlement_csv(request):
    log(_u(request), "EXPORT_SETTLEMENT", closing.settlement_name())
    return _csv_response(closing.settlement_csv(), closing.settlement_name())


# =============================================================== purge
@admin_only
def admin_purge(request):
    s = EventSetting.get()
    if request.method == "POST":
        if request.POST.get("confirm", "").strip() != "ลบข้อมูล":
            messages.error(request, "พิมพ์คำว่า ลบข้อมูล เพื่อยืนยัน")
            return redirect("/console/purge/")
        try:
            rep = closing.purge(_u(request))
            messages.success(request, f"ล้างข้อมูลแล้ว · รายงาน #{rep.id} — อย่าลืมล้างข้อมูลฝั่ง WD ด้วย")
        except ValueError as e:
            messages.error(request, str(e))
        return redirect("/console/purge/")
    return render(request, "console/admin_purge.html", {"nav": "purge", "s": s, "counts": closing.purge_counts(),
                                                        "reports": PurgeReport.objects.order_by("-created_at")[:10]})


@admin_only
def admin_purge_report(request, report_id, fmt):
    rep = get_object_or_404(PurgeReport, pk=report_id)
    if fmt == "pdf":
        resp = HttpResponse(closing.report_pdf(rep), content_type="application/pdf")
    elif fmt == "json":
        resp = HttpResponse(closing.report_json(rep), content_type="application/json; charset=utf-8")
    else:
        return HttpResponse(status=404)
    resp["Content-Disposition"] = f'attachment; filename="purge_report_{rep.id}.{fmt}"'
    return resp


# =============================================================== test scan (no deduction)
@admin_only
def admin_test_scan(request):
    return render(request, "console/admin_test_scan.html", {
        "nav": "test", "shops": Shop.objects.filter(kind=Shop.FOOD).order_by("code")[:200],
        "points": Shop.objects.filter(kind=Shop.WATER_POINT).order_by("code")})


@admin_only
@require_POST
def admin_test_scan_api(request):
    try:
        body = json.loads(request.body or "{}")
    except ValueError:
        return JsonResponse({"error": "bad json"}, status=400)
    sh = Shop.objects.filter(code=body.get("shop", "")).first()
    if not sh:
        return JsonResponse({"error": "เลือกร้าน/จุด"}, status=400)
    return JsonResponse(redeem.scan(body.get("content", ""), sh, dry=True))


# =============================================================== audit
@admin_only
def admin_audit(request):
    page = Paginator(AuditLog.objects.all(), 100).get_page(request.GET.get("page"))
    return render(request, "console/admin_audit.html", {"nav": "audit", "page": page})
