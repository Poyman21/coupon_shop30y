# coupon_web

ระบบคูปองอาหารและน้ำดื่มสำหรับงานอีเวนต์ ร้านอาหารและจุดแจกน้ำใช้มือถือสแกน QR บนคูปองกระดาษผ่านเว็บแอป (สแกนตอนออฟไลน์ได้ แล้วส่งยอดทีหลัง) ส่วน admin / staff ใช้ console ดูยอดแบบเรียลไทม์ จัดการคูปองและร้าน พิมพ์การ์ดเข้าร้าน ปิดยอด และออกรายงาน

Django 6.1 · Postgres (prod) / SQLite (dev) · deploy บน Render

## ความเป็นส่วนตัว

ระบบนี้**ไม่เก็บข้อมูลบุคคล**
- คูปองหนึ่งใบมีแค่ token สุ่ม 16 ตัว (จาก `secrets`) กับรหัสอ้างอิง `XXXX-XXXX` ที่พิมพ์บนคูปอง ไม่มีอะไรผูกกับตัวคน
- ไม่มีตารางหรือคอลัมน์พนักงาน และไม่เก็บ IP, user agent หรือข้อมูลเครื่อง โดยแต่ละเครื่องของร้านจะมีแค่ชื่อเรียกว่า "เครื่อง 1", "เครื่อง 2"
- ไฟล์ CSV ที่มีคอลัมน์ข้อมูลบุคคล (รหัสพนักงาน ชื่อ แผนก หัวหน้า อีเมล ฯลฯ) จะถูกปฏิเสธทั้งไฟล์
- บัญชี admin / staff มีแค่ username ไม่มีชื่อจริงหรือรหัสพนักงาน และ audit log บันทึกว่าบัญชีไหนทำอะไร ไม่เก็บ IP
- `shop/tests/test_privacy.py` กับ `console/tests/test_privacy.py` ตรวจ schema จริงไว้ไม่ให้มีคอลัมน์แบบนี้หลุดเข้ามา

## โครงสร้าง

```
config/            settings (อ่านค่าจาก env), urls
shop/              แอปร้านอาหาร / จุดแจกน้ำ (มือถือ)
  models.py        EventSetting, Coupon, Shop, ShopDevice, Redemption
  views.py         หน้าร้าน + API สแกน
  services/        access (รหัสเข้าร้าน + cookie เครื่อง) · redeem (กติกาการสแกน)
  tokens.py        รูปแบบ token, short code, เนื้อหา QR
  management/commands/
    seed_demo      ข้อมูลทดลองสำหรับ dev
    ensure_admin   สร้าง superuser จาก env (ใช้ตอน build บน Render)
console/           หน้า admin / staff (ยกมาจาก host_app ของ coupon_wdprb30y/django_sim)
  models.py        StaffProfile (role + MFA), ImportJob, AuditLog, PurgeReport, SiteMap
  perms.py         สิทธิ์ Admin / Staff-WD / Staff-CW
  views_auth.py    login (+ authenticator 6 หลัก, ล็อกเมื่อใส่รหัสผิด 5 ครั้ง)
  views_admin.py   /console/* + ปิดยอด
  views_staff.py   /staff/* dashboard, monitor, เป้าร้าน, รายงาน, เก็บตก
  views_map.py     แผนที่ร้าน
  services/        stats · importer · shops (การ์ด PDF) · closing (ปิดยอด / ล้างข้อมูล) · reports (PDF / Excel)
```

## เริ่มใช้งานบนเครื่อง (dev)

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env                       # DEBUG=1
.venv/bin/python manage.py migrate
.venv/bin/python manage.py seed_demo       # --reset = ล้างร้าน/คูปอง/การสแกนก่อน
.venv/bin/python manage.py runserver
```

`seed_demo` จะสร้างข้อมูลเหล่านี้:
- ร้านอาหาร S001–S008 และจุดแจกน้ำ W01–W03 พร้อมออกรหัสเข้าร้านให้ทุกแห่ง
- คูปองอาหาร 400 ใบ และคูปองน้ำ 300 ใบ
- ช่วงสแกนเป็นวันนี้ทั้งวัน
- บัญชี `admin` / `admin123` (superuser) และ `staff01` / `staff123` (staff)

เข้า console ที่ http://127.0.0.1:8000/login/ ลิงก์ รหัส และการ์ด QR เข้าร้านอยู่ที่ `/console/shops/` ในโหมด dev หน้าสแกนจะมีปุ่ม "จำลองการสแกน" ให้ลองได้โดยไม่ต้องใช้กล้อง

> อย่ารัน `seed_demo` บน production เพราะจะได้บัญชีที่ใช้รหัสผ่านตั้งต้นติดไปด้วย

ไม่ตั้ง `DATABASE_URL` จะใช้ `db.sqlite3` ถ้าตั้งจะใช้ Postgres

## เทสต์

```bash
.venv/bin/python manage.py test shop console
```

ถ้าจะทดสอบกับ Postgres ให้ตั้ง `DATABASE_URL` ก่อนรัน

## หน้าต่าง ๆ

| URL | ใช้ทำอะไร | สิทธิ์ |
|---|---|---|
| `/` | หน้าแรกของแอปร้าน | ทุกคน |
| `/j/<token>` | ลิงก์จาก QR บนการ์ดเข้าร้าน กดแล้วเข้าร้านทันที | ทุกคน |
| `/shop/join/` · `/shop/` | ร้านอาหาร: เข้าด้วยรหัสร้าน + รหัส 8 ตัว แล้วสแกน / ดูประวัติ | เครื่องที่เข้าร้านแล้ว |
| `/water-point/join/` · `/water-point/` | จุดแจกน้ำ ใช้งานแบบเดียวกับร้านอาหาร | เครื่องที่เข้าจุดแล้ว |
| `/login/` | เข้าสู่ระบบ admin / staff (`/admin/login/` ก็ส่งมาที่นี่) | — |
| `/staff/` · `/staff/water/` | dashboard อาหาร / น้ำดื่ม | ทุก role |
| `/staff/shops/` · `/staff/points/` · `/staff/map/` · `/staff/shop/<code>/` | monitor รายร้าน รายจุด แผนที่สด | ทุก role |
| `/staff/reports/` | รายงานรายร้าน / รายจุด (CSV · PDF · Excel) | ทุก role |
| `/staff/allocate/` | ตั้งเป้าร้าน (Admin แก้ชื่อ / โซน / label ได้ด้วย) | Admin · Staff-WD |
| `/staff/backfill/` | เก็บตกคูปองที่ร้านเก็บไว้ตอนมือถือบันทึกไม่ได้ | Admin · Staff-WD |
| `/settlement/` | สรุปยอดส่งมอบ ปิดยอด (ล็อกการสแกน) settlement CSV | Admin · Staff-WD |
| `/console/food/` · `/console/water/` | batch คูปอง อัปโหลด CSV (dry run → ยืนยัน) ค้นหา / ยกเลิกคูปอง | Admin |
| `/console/shops/` | ร้าน / จุด เพิ่ม · import CSV · การ์ด QR PDF · ลิงก์ CSV · เปลี่ยนรหัส | Admin |
| `/console/map/` | อัปโหลดรูปแผนที่ วางร้านบนแผนที่ | Admin |
| `/console/users/` | บัญชี role รีเซ็ตรหัสผ่าน เปิด authenticator | Admin |
| `/console/settings/` | ชื่องาน ช่วงสแกน แจ้งเตือนร้านขาดการติดต่อ | Admin |
| `/console/export/` · `/console/test-scan/` · `/console/purge/` · `/console/audit/` | export ข้อมูลดิบ · ทดสอบสแกน (ไม่ตัดสิทธิ์) · ล้างข้อมูลหลังงาน · audit log | Admin |
| `/admin/` | Django admin แก้ข้อมูลดิบ | Admin |

**Role:** Admin = superuser · Staff-WD = `is_staff` (ค่าเริ่มต้น) · Staff-CW = `is_staff` + role CW ดู monitor / dashboard / แผนที่ และ export รายงานได้เท่านั้น ตั้ง role ได้ที่ `/console/users/`

## นำเข้า CSV

ไฟล์เป็น UTF-8 (มี BOM ได้) และหัวคอลัมน์ต้องตรงตามนี้

**ร้าน / จุดแจกน้ำ** (`/console/shops/`): `kind` = `FOOD` หรือ `WATER_POINT` ถ้า `code` ซ้ำกับที่มีอยู่จะเป็นการแก้ข้อมูลร้านเดิม

```csv
code,name,zone,kind,target_qty
S001,ร้านข้าวมันไก่,A,FOOD,100
W01,จุดแจกน้ำ 1,A,WATER_POINT,
```

**คูปอง** (`/console/food/` สำหรับอาหาร · `/console/water/` สำหรับน้ำ): ใช้คอลัมน์ชุดเดียวกับไฟล์ที่ export จากระบบ WD
- `type` = `FOOD` (หน้าอาหาร) หรือ `WATER_COUPON` (หน้าน้ำ)
- `short_code` ต้องเป็น 8 ตัวแรกของ token ในรูปแบบ `XXXX-XXXX`
- เวลาต้องระบุ timezone ด้วย
- อัปโหลดแล้วจะได้หน้า dry run ก่อน (ใหม่ / เปลี่ยน / มีอยู่แล้ว) กดยืนยันจึงเข้าระบบ อัปโหลดไฟล์เดิมซ้ำไม่เกิดคูปองซ้ำ
- แนบ `<file>.manifest.json` จาก WD ได้ (ไม่บังคับ) ถ้าแนบ SHA-256 และจำนวนแถวต้องตรง

```csv
token,short_code,type,max_uses,valid_from,valid_to,batch_id
7KQ2M9XHR4TBNC3P,7KQ2-M9XH,FOOD,1,2026-12-22T08:00:00+07:00,2026-12-22T20:00:00+07:00,B001
```

QR บนคูปองมีเนื้อหาเป็น `WD30|F|<token>` สำหรับคูปองอาหาร หรือ `WD30|W|<token>` สำหรับคูปองน้ำ ถ้า QR อ่านไม่ได้ ร้านพิมพ์รหัสอ้างอิงแทนได้

## Deploy บน Render

ในโปรเจกต์มี `render.yaml` เป็น Blueprint ซึ่งสร้าง web service 1 ตัวและ Postgres 1 ตัวที่ region singapore

1. push repo นี้ขึ้น GitHub
2. ที่ Render เลือก **New → Blueprint** แล้วเลือก repo นี้
3. ตั้ง `DJANGO_SUPERUSER_USERNAME` และ `DJANGO_SUPERUSER_PASSWORD` ซึ่งจะใช้เป็นบัญชี admin แรก ส่วน `SECRET_KEY` Render สุ่มให้เอง
4. หลัง deploy เสร็จ ทำตามลำดับนี้:
   1. login ที่ `/login/` แล้วตั้งช่วงเวลาสแกนที่ `/console/settings/`
   2. นำเข้าร้านที่ `/console/shops/` และคูปองที่ `/console/food/` · `/console/water/`
   3. ที่ `/console/shops/` ดาวน์โหลดการ์ด QR (PDF) ร้านที่ยังไม่มีรหัสจะถูกออกให้อัตโนมัติ
   4. อัปโหลดรูปแผนที่และวางร้านที่ `/console/map/` ถ้าต้องการ
   5. สร้างบัญชี staff ที่ `/console/users/` และเปิด authenticator ของ admin

ตอน build Render จะรัน `build.sh` ซึ่งทำ `pip install`, `collectstatic`, `migrate` และ `ensure_admin`

**ข้อควรรู้**
- **ห้ามเปลี่ยน `SECRET_KEY`** เพราะลิงก์และรหัสเข้าร้านคำนวณจาก `SECRET_KEY` ถ้าเปลี่ยน หรือลบ service แล้วสร้างใหม่ การ์ดทุกใบจะใช้ไม่ได้ ต้องพิมพ์ใหม่ทั้งหมด จึงควรพิมพ์การ์ดหลังได้ deploy ตัวจริงแล้วเท่านั้น
- **DB ใหม่จะตั้งช่วงสแกนเป็นวัน `EVENT_DATE`** (ค่าเริ่มต้น 2026-12-22) เวลา 08:00–20:00 ถ้าจะทดลองก่อนวันงาน ให้แก้ช่วงเวลาที่ `/console/settings/`
- **บน Render ตั้ง `DEMO_MODE=0`** จึงไม่มีปุ่มจำลองการสแกน
- **รูปแผนที่เก็บในฐานข้อมูล** เพราะดิสก์ของ Render หายทุกครั้งที่ deploy repo นี้ไม่มีรูปแผนที่ (repo เป็น public) ต้องอัปโหลดเองหลัง deploy
- **plan free** web service จะหลับเมื่อไม่มีคนใช้ และ Postgres แบบ free มีวันหมดอายุ สำหรับวันงานจริงควรใช้ plan แบบเสียเงิน

ตรวจ config ของ production บนเครื่องได้ด้วยคำสั่งนี้ (ผลควรเหลือแค่คำเตือนเรื่อง HSTS ซึ่งเปิดได้ด้วย `SECURE_HSTS_SECONDS` เมื่อพร้อม):

```bash
DEBUG=0 SECRET_KEY=x ALLOWED_HOSTS=localhost .venv/bin/python manage.py check --deploy
```

## ตัวแปร env

| ตัวแปร | ความหมาย |
|---|---|
| `DEBUG` | `1` = โหมด dev (ค่าเริ่มต้น `0`) |
| `SECRET_KEY` | ต้องตั้งเมื่อ `DEBUG=0` ใช้ sign ลิงก์เข้าร้านและ cookie ของเครื่อง |
| `DATABASE_URL` | ไม่ตั้ง = SQLite · ตั้ง = Postgres |
| `ALLOWED_HOSTS` · `CSRF_TRUSTED_ORIGINS` | คั่นด้วยจุลภาค (บน Render เพิ่ม hostname ให้อัตโนมัติ) |
| `DEMO_MODE` | ปุ่มจำลองการสแกน (ค่าเริ่มต้นตาม `DEBUG`) |
| `EVENT_DATE` | วันงานสำหรับช่วงสแกนตั้งต้นของ DB ใหม่ |
| `SECURE_HSTS_SECONDS` | เปิด HSTS (ค่าเริ่มต้น `0`) |
| `DJANGO_SUPERUSER_USERNAME` · `DJANGO_SUPERUSER_PASSWORD` | ให้ `ensure_admin` สร้าง superuser แรก |
