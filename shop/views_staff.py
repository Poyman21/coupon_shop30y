"""Staff pages: dashboards, shop login cards, CSV import. Django login; `is_staff` to view,
superuser to change things (issue codes, import)."""
from django.contrib import messages
from django.contrib.auth.decorators import user_passes_test
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from shop.models import Shop
from shop.services import access, importer, stats

staff_required = user_passes_test(lambda u: u.is_active and u.is_staff)
admin_required = user_passes_test(lambda u: u.is_active and u.is_superuser)


@staff_required
def dashboard_food(request):
    return render(request, "shop/dash_food.html", {"nav": "dash"})


@staff_required
def dashboard_water(request):
    return render(request, "shop/dash_water.html", {"nav": "dash"})


@staff_required
def api_food(request):
    return JsonResponse(stats.food_summary())


@staff_required
def api_water(request):
    return JsonResponse(stats.water_summary())


@staff_required
def cards(request):
    """Every shop's login link (as a QR) + typed code, ready to print."""
    origin = request.build_absolute_uri("/").rstrip("/")
    rows = [{"shop": s, "url": origin + access.login_path(s) if access.is_issued(s) else None,
             "code": access.pretty_code(access.current_code(s))} for s in Shop.objects.all()]
    return render(request, "shop/staff_cards.html", {"nav": "cards", "rows": rows, "origin": origin})


@admin_required
@require_POST
def issue(request):
    """Issue codes: one shop (`code`, kills its old link + devices) or every shop not issued yet."""
    code = request.POST.get("code")
    if code:
        access.issue_code(get_object_or_404(Shop, code=code))
        messages.success(request, f"ออกรหัส + ลิงก์ใหม่ให้ {code} แล้ว · เครื่องเดิมของร้านนี้หลุดทั้งหมด")
    else:
        todo = [s for s in Shop.objects.all() if not access.is_issued(s)]
        for s in todo:
            access.issue_code(s)
        messages.success(request, f"ออกรหัสให้ร้าน/จุดที่ยังไม่มี {len(todo)} แห่ง")
    return redirect("/staff/cards/")


@admin_required
def import_csv(request):
    if request.method == "POST":
        f = request.FILES.get("file")
        what = request.POST.get("what")
        if not f:
            messages.error(request, "เลือกไฟล์ CSV ก่อน")
        else:
            try:
                if what == "shops":
                    c, u = importer.import_shops(f.read())
                    messages.success(request, f"ร้าน/จุด: เพิ่ม {c} · ปรับ {u}")
                else:
                    a, s = importer.import_coupons(f.read())
                    messages.success(request, f"คูปอง: เพิ่ม {a} ใบ" + (f" · ข้าม {s} ใบที่มีอยู่แล้ว" if s else ""))
            except (ValueError, UnicodeDecodeError) as e:
                messages.error(request, f"นำเข้าไม่ได้: {e}")
        return redirect("/staff/import/")
    return render(request, "shop/staff_import.html", {"nav": "import", "coupon_cols": ",".join(importer.COUPON_COLUMNS),
                                                      "shop_cols": ",".join(importer.SHOP_COLUMNS)})
