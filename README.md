# coupon_web

ระบบคูปองอาหารและน้ำดื่มสำหรับงานอีเวนต์ ร้านอาหารและจุดแจกน้ำใช้มือถือสแกน QR บนคูปองกระดาษผ่านเว็บแอป (สแกนตอนออฟไลน์ได้ แล้วส่งยอดทีหลัง) ส่วน staff ดูยอดแบบเรียลไทม์ได้จาก dashboard

Django 6.1 · Postgres (prod) / SQLite (dev) · deploy บน Render

## ความเป็นส่วนตัว

ระบบนี้**ไม่เก็บข้อมูลบุคคล**
- คูปองหนึ่งใบมีแค่ token สุ่ม 16 ตัว (จาก `secrets`) กับรหัสอ้างอิง `XXXX-XXXX` ที่พิมพ์บนคูปอง ไม่มีอะไรผูกกับตัวคน
- ไม่มีตารางหรือคอลัมน์พนักงาน และไม่เก็บ IP, user agent หรือข้อมูลเครื่อง โดยแต่ละเครื่องของร้านจะมีแค่ชื่อเรียกว่า "เครื่อง 1", "เครื่อง 2"
- ไฟล์ CSV ที่มีคอลัมน์ข้อมูลบุคคล (รหัสพนักงาน ชื่อ แผนก หัวหน้า อีเมล ฯลฯ) จะถูกปฏิเสธทั้งไฟล์
- `shop/tests/test_privacy.py` ตรวจ schema จริงไว้ไม่ให้มีคอลัมน์แบบนี้หลุดเข้ามา

## โครงสร้าง

```
config/            settings (อ่านค่าจาก env), urls
shop/
  models.py        EventSetting, Coupon, Shop, ShopDevice, Redemption
  views.py         แอปร้านอาหาร / จุดแจกน้ำ (มือถือ)
  views_staff.py   dashboard, การ์ดเข้าร้าน, นำเข้า CSV
  services/        access (รหัสเข้าร้าน + cookie เครื่อง) · redeem · stats · importer
  tokens.py        รูปแบบ token, short code, เนื้อหา QR
  management/commands/
    seed_demo      ข้อมูลทดลองสำหรับ dev
    ensure_admin   สร้าง superuser จาก env (ใช้ตอน build บน Render)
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

ลิงก์และรหัสเข้าร้านดูได้ที่ http://127.0.0.1:8000/staff/cards/ ในโหมด dev หน้าสแกนจะมีปุ่ม "จำลองการสแกน" ให้ลองได้โดยไม่ต้องใช้กล้อง

> อย่ารัน `seed_demo` บน production เพราะจะได้บัญชีที่ใช้รหัสผ่านตั้งต้นติดไปด้วย

ไม่ตั้ง `DATABASE_URL` จะใช้ `db.sqlite3` ถ้าตั้งจะใช้ Postgres

## เทสต์

```bash
.venv/bin/python manage.py test shop
```

ถ้าจะทดสอบกับ Postgres ให้ตั้ง `DATABASE_URL` ก่อนรัน

## หน้าต่าง ๆ

| URL | ใช้ทำอะไร | สิทธิ์ |
|---|---|---|
| `/` | หน้าแรกของแอปร้าน | ทุกคน |
| `/j/<token>` | ลิงก์จาก QR บนการ์ดเข้าร้าน กดแล้วเข้าร้านทันที | ทุกคน |
| `/shop/join/` · `/shop/` | ร้านอาหาร: เข้าด้วยรหัสร้าน + รหัส 8 ตัว แล้วสแกน / ดูประวัติ | เครื่องที่เข้าร้านแล้ว |
| `/water-point/join/` · `/water-point/` | จุดแจกน้ำ ใช้งานแบบเดียวกับร้านอาหาร | เครื่องที่เข้าจุดแล้ว |
| `/staff/` · `/staff/water/` | dashboard ร้านอาหาร / จุดแจกน้ำ | staff |
| `/staff/cards/` | การ์ด QR + รหัสเข้าร้าน พร้อมพิมพ์ | staff (ออกหรือเปลี่ยนรหัสได้เฉพาะ superuser) |
| `/staff/import/` | นำเข้า CSV ร้านและคูปอง | superuser |
| `/admin/` | Django admin เช่น ตั้งช่วงสแกน, ยกเลิกคูปอง, ปิดยอด | superuser |

## นำเข้า CSV (`/staff/import/`)

ไฟล์เป็น UTF-8 (มี BOM ได้) และหัวคอลัมน์ต้องตรงตามนี้

**ร้าน / จุดแจกน้ำ**: `kind` = `FOOD` หรือ `WATER_POINT` ถ้า `code` ซ้ำกับที่มีอยู่จะเป็นการแก้ข้อมูลร้านเดิม

```csv
code,name,zone,kind,target_qty
S001,ร้านข้าวมันไก่,A,FOOD,100
W01,จุดแจกน้ำ 1,A,WATER_POINT,
```

**คูปอง**: ใช้คอลัมน์ชุดเดียวกับไฟล์ที่ export จากระบบ WD
- `type` = `FOOD` หรือ `WATER_COUPON`
- `short_code` ต้องเป็น 8 ตัวแรกของ token ในรูปแบบ `XXXX-XXXX`
- เวลาต้องระบุ timezone ด้วย
- token ที่มีอยู่แล้วจะถูกข้าม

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
   1. เข้า `/admin/` → **ตั้งค่างาน** แล้วตั้งช่วงเวลาสแกน
   2. ที่ `/staff/import/` นำเข้าร้านและคูปอง
   3. ที่ `/staff/cards/` กด "ออกรหัสให้ร้านที่ยังไม่มี" แล้วพิมพ์การ์ด
   4. สร้างบัญชี staff เพิ่มใน `/admin/` ถ้าต้องการ

ตอน build Render จะรัน `build.sh` ซึ่งทำ `pip install`, `collectstatic`, `migrate` และ `ensure_admin`

**ข้อควรรู้**
- **ห้ามเปลี่ยน `SECRET_KEY`** เพราะลิงก์และรหัสเข้าร้านคำนวณจาก `SECRET_KEY` ถ้าเปลี่ยน หรือลบ service แล้วสร้างใหม่ การ์ดทุกใบจะใช้ไม่ได้ ต้องพิมพ์ใหม่ทั้งหมด จึงควรพิมพ์การ์ดหลังได้ deploy ตัวจริงแล้วเท่านั้น
- **DB ใหม่จะตั้งช่วงสแกนเป็นวัน `EVENT_DATE`** (ค่าเริ่มต้น 2026-12-22) เวลา 08:00–20:00 ถ้าจะทดลองก่อนวันงาน ให้แก้ช่วงเวลาใน admin
- **บน Render ตั้ง `DEMO_MODE=0`** จึงไม่มีปุ่มจำลองการสแกน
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
