"""Staff login: password, then a 6-digit authenticator code for accounts that turned MFA on.
Django admin's own login page redirects here, so MFA and the throttle apply to /admin/ too."""
import hashlib

import pyotp
from django.contrib import messages
from django.contrib.auth import authenticate, get_user_model, login, logout
from django.core.cache import cache
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from console.models import StaffProfile, log
from console.perms import ADMIN, role_of

# LOGIN_MAX_FAILS wrong passwords for one username from one client -> locked for LOGIN_LOCK_SEC.
# Kept in the in-memory cache only (hashed key, nothing written to disk or logs).
LOGIN_MAX_FAILS, LOGIN_LOCK_SEC = 5, 15 * 60


def home_for(user):
    return "/console/food/" if role_of(user) == ADMIN else "/staff/"


def _throttle_key(request, name):
    ip = request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[0].strip() or request.META.get("REMOTE_ADDR", "")
    return "loginfail:" + hashlib.sha256(f"{name.lower()}|{ip}".encode()).hexdigest()[:32]


def _mfa_secret(user):
    return StaffProfile.objects.filter(user=user).values_list("mfa_secret", flat=True).first() or ""


def login_view(request):
    nxt = request.GET.get("next") or request.POST.get("next") or ""
    if request.user.is_authenticated and role_of(request.user) and request.method == "GET":
        return redirect(home_for(request.user))
    if request.method == "POST":
        # phones auto-capitalise / append a space ("Admin ") -- match the username case-insensitively
        name = request.POST.get("username", "").strip()
        key = _throttle_key(request, name)
        if cache.get(key, 0) >= LOGIN_MAX_FAILS:
            messages.error(request, "ใส่รหัสผิดหลายครั้ง — ลองใหม่ใน 15 นาที")
            return redirect(request.get_full_path())
        match = get_user_model().objects.filter(username__iexact=name).values_list("username", flat=True).first()
        u = authenticate(request, username=match or name, password=request.POST.get("password", ""))
        if u is None or not role_of(u):
            cache.set(key, cache.get(key, 0) + 1, LOGIN_LOCK_SEC)
            messages.error(request, "ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง")
            return redirect(request.get_full_path())
        cache.delete(key)
        if _mfa_secret(u):
            request.session["mfa_pending"] = u.pk
            request.session["mfa_next"] = nxt
            return redirect("/login/mfa/")
        return _finish_login(request, u, nxt)
    return render(request, "console/login.html", {"next": nxt})


def _finish_login(request, user, nxt):
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    log(user.username, "LOGIN", role_of(user))
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}):
        return redirect(nxt)
    return redirect(home_for(user))


def login_mfa(request):
    pk = request.session.get("mfa_pending")
    if not pk:
        return redirect("/login/")
    u = get_user_model().objects.filter(pk=pk, is_active=True).first()
    if request.method == "POST" and u:
        if pyotp.TOTP(_mfa_secret(u)).verify(request.POST.get("code", "").strip(), valid_window=1):
            nxt = request.session.pop("mfa_next", "")
            request.session.pop("mfa_pending", None)
            request.session.pop("mfa_fails", None)
            return _finish_login(request, u, nxt)
        fails = request.session.get("mfa_fails", 0) + 1
        if fails >= LOGIN_MAX_FAILS:  # start over from the password step
            for k in ("mfa_pending", "mfa_next", "mfa_fails"):
                request.session.pop(k, None)
            messages.error(request, "ใส่รหัส authenticator ผิดหลายครั้ง — เข้าสู่ระบบใหม่")
            return redirect("/login/")
        request.session["mfa_fails"] = fails
        messages.error(request, "รหัส authenticator ไม่ถูกต้อง")
    return render(request, "console/login_mfa.html", {"u": u})


@require_POST
def logout_view(request):
    logout(request)
    return redirect("/login/")
