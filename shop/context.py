from django.conf import settings
from django.utils import timezone

from shop.models import EventSetting

# bump when scanner.js / scan-worker.js change, so phones do not keep a cached old scanner
SCAN_V = "3"


def clock():
    t = timezone.localtime()
    return {"hm": f"{t:%H:%M}", "iso": t.isoformat()}


def shop_context(request):
    if request.path.startswith(("/admin/", "/static/")):
        return {}
    return {"event": EventSetting.get(), "clock": clock(), "demo_mode": settings.DEMO_MODE,
            "csrf_cookie_name": settings.CSRF_COOKIE_NAME, "scan_v": SCAN_V}
