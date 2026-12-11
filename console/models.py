"""Console data: staff roles + MFA, CSV import jobs, audit log, purge reports, the site map image.

PRIVACY: accounts are a username only (e.g. staff01) -- no real name, no employee id. The audit log
records which account did what, never an IP. tests/test_privacy.py checks the real schema.
"""
from django.conf import settings
from django.db import models


class StaffProfile(models.Model):
    """Extra fields for a Django user. Role: superuser = Admin · is_staff = Staff-WD (default) or Staff-CW."""
    # STAFF = Staff-WD (WD's own staff: every dashboard, report and settlement page)
    # CW    = Staff-CW (the hired organiser running food + water: monitor + shop reports only)
    STAFF, CW = "STAFF", "CW"
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="console")
    role = models.CharField(max_length=6, default=STAFF, choices=[(STAFF, "Staff-WD"), (CW, "Staff-CW")])
    mfa_secret = models.CharField(max_length=64, blank=True)

    def __str__(self):
        return f"{self.user} · {self.role}"


class ImportJob(models.Model):
    kind = models.CharField(max_length=12)  # FOOD | WATER_COUPON
    filename = models.CharField(max_length=200)
    sha256 = models.CharField(max_length=64)
    data = models.BinaryField(null=True, blank=True)  # staged until confirmed, then cleared
    manifest = models.JSONField(null=True, blank=True)
    status = models.CharField(max_length=10)  # DRY_RUN | APPLIED | REJECTED | CANCELLED
    summary = models.JSONField(default=dict)
    created_by = models.CharField(max_length=60)
    created_at = models.DateTimeField(auto_now_add=True)
    applied_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]


class AuditLog(models.Model):
    actor = models.CharField(max_length=60)
    action = models.CharField(max_length=40)
    target = models.CharField(max_length=120, blank=True)
    detail = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]


class PurgeReport(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    actor = models.CharField(max_length=60)
    counts = models.JSONField(default=dict)


class SiteMap(models.Model):
    """Singleton (pk=1): the site photo shops are placed on. Kept in the database because the disk of
    a Render web service is wiped on every deploy. Served only to logged-in staff."""
    image = models.BinaryField()  # JPEG
    width = models.PositiveIntegerField()
    height = models.PositiveIntegerField()
    updated_at = models.DateTimeField(auto_now=True)


def log(actor, action, target="", detail=""):
    AuditLog.objects.create(actor=str(actor)[:60], action=action, target=str(target)[:120], detail=detail)
