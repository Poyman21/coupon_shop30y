"""Permission checks, enforced on the server for every view and API (never by hiding menus).

Roles (Django login):
  * Admin    -- superuser: everything under /console/
  * Staff-WD -- is_staff: every staff page (dashboards, monitor, reports, settlement, targets, backfill)
  * Staff-CW -- is_staff + StaffProfile.role CW: monitor + shop / point reports only
A shop device cookie never authenticates anything here, so a shop calling the dashboard gets 403.
"""
from functools import wraps

from django.http import JsonResponse
from django.shortcuts import redirect, render

from console.models import StaffProfile

ADMIN, STAFF, CW = "ADMIN", StaffProfile.STAFF, StaffProfile.CW
ROLE_LABELS = {ADMIN: "Admin", STAFF: "Staff-WD", CW: "Staff-CW"}


def stored_role(user):
    """The account's role whether or not it is active: ADMIN / STAFF / CW, or None (not a console account)."""
    if user.is_superuser:
        return ADMIN
    if not user.is_staff:
        return None
    p = getattr(user, "console", None)  # RelatedObjectDoesNotExist is an AttributeError
    return CW if p and p.role == CW else STAFF


def role_of(user):
    """ADMIN / STAFF / CW for a logged-in active console account, else None."""
    return stored_role(user) if user.is_authenticated and user.is_active else None


def _is_api(request):
    return "/api/" in request.path or request.headers.get("Accept", "").startswith("application/json")


def forbidden(request, msg="ไม่มีสิทธิ์เข้าถึง"):
    if _is_api(request):
        return JsonResponse({"error": msg, "code": 403}, status=403)
    return render(request, "console/403.html", {"msg": msg}, status=403)


def roles(*allowed):
    def deco(view):
        @wraps(view)
        def wrapper(request, *a, **kw):
            if not request.user.is_authenticated:
                if _is_api(request):
                    return JsonResponse({"error": "ต้องเข้าสู่ระบบ", "code": 403}, status=403)
                return redirect(f"/login/?next={request.get_full_path()}")
            if role_of(request.user) not in allowed:
                return forbidden(request)
            return view(request, *a, **kw)
        return wrapper
    return deco


admin_only = roles(ADMIN)
admin_or_staff = roles(ADMIN, STAFF)       # Admin + Staff-WD
monitor_roles = roles(ADMIN, STAFF, CW)    # + Staff-CW: dashboards, monitor, map, shop reports


def can_adjust_targets(user):
    return role_of(user) in (ADMIN, STAFF)
