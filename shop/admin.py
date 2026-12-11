from django.contrib import admin, messages

from shop.models import Coupon, EventSetting, Redemption, Shop, ShopDevice
from shop.services import access

admin.site.site_header = admin.site.site_title = "Coupon · จัดการข้อมูล"


@admin.register(EventSetting)
class EventSettingAdmin(admin.ModelAdmin):
    list_display = ["event_name", "scan_open_at", "scan_close_at", "settled_at"]

    def has_add_permission(self, request):
        return not EventSetting.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Shop)
class ShopAdmin(admin.ModelAdmin):
    list_display = ["code", "name", "zone", "kind", "target_qty", "status", "issued"]
    list_filter = ["kind", "status", "zone"]
    search_fields = ["code", "name"]
    readonly_fields = ["login_code"]
    actions = ["issue_codes"]

    @admin.display(boolean=True, description="ออกรหัสแล้ว")
    def issued(self, obj):
        return access.is_issued(obj)

    @admin.display(description="รหัสเข้า 8 ตัว")
    def login_code(self, obj):
        return access.pretty_code(access.current_code(obj)) if obj.pk else "—"

    @admin.action(description="ออกรหัส + ลิงก์ใหม่ (เครื่องเดิมหลุด)")
    def issue_codes(self, request, queryset):
        for s in queryset:
            access.issue_code(s)
        messages.success(request, f"ออกรหัสใหม่ {queryset.count()} แห่ง · ดู QR ที่หน้า การ์ดเข้าร้าน")


@admin.register(Coupon)
class CouponAdmin(admin.ModelAdmin):
    list_display = ["short_code", "kind", "status", "uses_left", "max_uses", "batch_id", "valid_from", "valid_to"]
    list_filter = ["kind", "status", "batch_id"]
    search_fields = ["short_code", "token"]
    actions = ["void"]

    def get_readonly_fields(self, request, obj=None):
        return ["token", "short_code", "imported_at"] if obj else ["imported_at"]

    @admin.action(description="ยกเลิกคูปอง (VOID)")
    def void(self, request, queryset):
        n = queryset.update(status=Coupon.VOID)
        messages.success(request, f"ยกเลิก {n} ใบ")


@admin.register(ShopDevice)
class ShopDeviceAdmin(admin.ModelAdmin):
    list_display = ["shop", "device_label", "last_seen_at", "revoked"]
    list_filter = ["revoked", "shop__kind"]
    search_fields = ["shop__code"]
    readonly_fields = ["shop", "device_label", "access_code_version", "first_seen_at", "last_seen_at"]

    def has_add_permission(self, request):
        return False


@admin.register(Redemption)
class RedemptionAdmin(admin.ModelAdmin):
    list_display = ["created_at", "shop", "kind", "result", "token", "device", "source"]
    list_filter = ["kind", "result", "source"]
    search_fields = ["shop__code", "token"]
    date_hierarchy = "created_at"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
