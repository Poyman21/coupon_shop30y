import json

from django.test import TestCase

from console.models import ImportJob
from console.services import importer
from console.services.csvfile import sha256
from shop import tokens
from shop.models import Coupon, Shop

HEAD = "token,short_code,type,max_uses,valid_from,valid_to,batch_id\n"


def row(t, kind="FOOD", batch="B1"):
    return f"{t},{tokens.short_code_of(t)},{kind},1,2026-12-22T08:00:00+07:00,2026-12-22T20:00:00+07:00,{batch}\n"


class CouponImportTests(TestCase):
    def test_dry_run_then_apply_then_reupload(self):
        a, b = tokens.random_token(), tokens.random_token()
        data = ("\ufeff" + HEAD + row(a) + row(b)).encode()
        job = importer.stage("FOOD", "f.csv", data, None, "ad")
        self.assertEqual(job.status, "DRY_RUN")
        self.assertEqual(job.summary["new"], 2)
        self.assertTrue(any("manifest" in w for w in job.summary["warnings"]))
        self.assertFalse(Coupon.objects.exists())  # nothing until confirmed
        self.assertEqual(importer.apply(job, "ad"), (2, 0, 0))
        job.refresh_from_db()
        self.assertIsNone(job.data)  # staged tokens dropped once applied
        again = importer.stage("FOOD", "f.csv", data, None, "ad")
        self.assertEqual((again.summary["same"], again.summary["new"]), (2, 0))
        self.assertEqual(Coupon.objects.count(), 2)

    def test_water_file_and_void_missing(self):
        a, b = tokens.random_token(), tokens.random_token()
        importer.apply(importer.stage("WATER_COUPON", "w.csv", (HEAD + row(a, "WATER_COUPON", "W1") + row(b, "WATER", "W1")).encode(), None, "ad"), "ad")
        self.assertEqual(Coupon.objects.filter(kind=Coupon.WATER).count(), 2)
        job = importer.stage("WATER_COUPON", "w2.csv", (HEAD + row(a, "WATER_COUPON", "W1")).encode(), None, "ad")
        self.assertEqual(job.summary["missing"], 1)
        importer.apply(job, "ad", void_missing=True)
        self.assertEqual(Coupon.objects.get(pk=b).status, Coupon.VOID)

    def test_wrong_type_for_page(self):
        job = importer.stage("FOOD", "x.csv", (HEAD + row(tokens.random_token(), "WATER_COUPON")).encode(), None, "ad")
        self.assertEqual(job.status, "REJECTED")

    def test_manifest_checked_when_given(self):
        data = (HEAD + row(tokens.random_token())).encode()
        good = json.dumps({"kind": "FOOD", "rows": 1, "sha256": sha256(data)}).encode()
        self.assertEqual(importer.stage("FOOD", "a.csv", data, good, "ad").status, "DRY_RUN")
        bad = json.dumps({"kind": "FOOD", "rows": 1, "sha256": "0" * 64}).encode()
        job = importer.stage("FOOD", "a.csv", data, bad, "ad")
        self.assertEqual(job.status, "REJECTED")
        self.assertIsNone(job.data)

    def test_refuses_personal_and_extra_columns(self):
        for head in (HEAD.strip() + ",employee_id\n", HEAD.strip() + ",note\n"):
            job = importer.stage("FOOD", "p.csv", head.encode(), None, "ad")
            self.assertEqual(job.status, "REJECTED", head)
        self.assertIn("ข้อมูลบุคคล", ImportJob.objects.order_by("id").first().summary["fatal"][0])

    def test_bad_rows(self):
        t = tokens.random_token()
        for body in (f"{t},AAAA-AAAA,FOOD,1,2026-12-22T08:00:00+07:00,2026-12-22T20:00:00+07:00,B\n", row(t).replace("+07:00", "")):
            job = importer.stage("FOOD", "b.csv", (HEAD + body).encode(), None, "ad")
            self.assertEqual(job.status, "REJECTED")
        self.assertFalse(Coupon.objects.exists())


class ShopImportTests(TestCase):
    def test_shops(self):
        data = "code,name,zone,kind,target_qty,price_per_unit\ns001,ร้านหนึ่ง,A,FOOD,100,45\nW01,จุดน้ำ,B,WATER_POINT,\n"
        self.assertEqual(importer.import_shops(data.encode()), (2, 0))
        self.assertEqual(Shop.objects.get(code="S001").target_qty, 100)

    def test_refuses_personal_columns(self):
        with self.assertRaisesMessage(ValueError, "ข้อมูลบุคคล"):
            importer.import_shops("code,name,zone,kind,target_qty,department\n".encode())
