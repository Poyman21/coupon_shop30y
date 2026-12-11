from django.test import TestCase

from shop import tokens
from shop.models import Coupon, Shop
from shop.services import importer

HEAD = "token,short_code,type,max_uses,valid_from,valid_to,batch_id\n"


def row(t, kind="FOOD"):
    return f"{t},{tokens.short_code_of(t)},{kind},1,2026-12-22T08:00:00+07:00,2026-12-22T20:00:00+07:00,B1\n"


class ImportTests(TestCase):
    def test_coupons_from_wd_export(self):
        a, b = tokens.random_token(), tokens.random_token()
        data = ("\ufeff" + HEAD + row(a) + row(b, "WATER_COUPON")).encode()
        self.assertEqual(importer.import_coupons(data), (2, 0))
        self.assertEqual(importer.import_coupons(data), (0, 2))  # re-upload: skipped, not duplicated
        self.assertEqual(Coupon.objects.get(pk=b).kind, Coupon.WATER)

    def test_refuses_personal_columns(self):
        data = ("token,short_code,type,max_uses,valid_from,valid_to,batch_id,employee_id\n").encode()
        with self.assertRaisesMessage(ValueError, "ข้อมูลบุคคล"):
            importer.import_coupons(data)
        with self.assertRaisesMessage(ValueError, "ข้อมูลบุคคล"):
            importer.import_shops("code,name,zone,kind,target_qty,department\n".encode())

    def test_bad_rows(self):
        t = tokens.random_token()
        with self.assertRaises(ValueError):
            importer.import_coupons((HEAD + f"{t},AAAA-AAAA,FOOD,1,2026-12-22T08:00:00+07:00,2026-12-22T20:00:00+07:00,B\n").encode())
        with self.assertRaises(ValueError):
            importer.import_coupons((HEAD + row(t).replace("+07:00", "")).encode())
        self.assertFalse(Coupon.objects.exists())

    def test_shops(self):
        data = "code,name,zone,kind,target_qty,price_per_unit\ns001,ร้านหนึ่ง,A,FOOD,100,45\nW01,จุดน้ำ,B,WATER_POINT,\n"
        self.assertEqual(importer.import_shops(data.encode()), (2, 0))
        self.assertEqual(Shop.objects.get(code="S001").target_qty, 100)
