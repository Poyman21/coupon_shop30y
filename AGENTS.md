# coupon_web

ระบบคูปองรุ่นใหม่ (เริ่มใหม่จาก `django-admin startproject` แทน `coupon_wdprb30y/django_sim`) · Django 6.1 · 1 project / 2 apps (`shop`, `console`) / 1 database · ตั้งใจ deploy ที่ Render

- โครงสร้าง: `config/` (settings อ่านค่าจาก env) · `shop/` (models ทั้งหมดของคูปอง/ร้าน, แอปร้านมือถือ, `services/` = access / redeem, static ที่ยกมาจากระบบเดิม) · `console/` (หน้า admin/staff ยกจาก `django_sim/host_app/hostcore` มาใช้ model ของ `shop`: `/console/*` Admin, `/staff/*`, `/settlement/*`, login + MFA; services = stats / importer / shops (การ์ด PDF) / closing / reports)
  - ตัดออกจาก hostcore: Simulator + นาฬิกา SIM (ใช้เวลาจริงเสมอ), น้ำ OTP เดิม, walkthrough/demo switch, shared-drop · รูปแผนที่เก็บใน DB (`SiteMap`) ไม่มีรูปตั้งต้นใน repo (repo public)
  - role: superuser = Admin · `is_staff` = Staff-WD · `is_staff` + `StaffProfile.role=CW` = Staff-CW (`console/perms.py`) · `/admin/login/` redirect ไป `/login/` (MFA + throttle)
- **ไม่มี PII**: DB เก็บแค่ token คูปอง + รหัสอ้างอิง (short_code) · CSV ที่มีคอลัมน์ข้อมูลบุคคลถูกปฏิเสธ · `shop/tests/test_privacy.py` ตรวจ schema
- dev: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && cp .env.example .env` → `.venv/bin/python manage.py migrate && .venv/bin/python manage.py seed_demo` → `.venv/bin/python manage.py runserver`
  - ไม่ตั้ง `DATABASE_URL` = SQLite (`db.sqlite3`) · ตั้ง = Postgres
  - seed: admin / admin123 (superuser) · staff01 / staff123 · ช่วงสแกน = วันนี้ทั้งวัน · ลิงก์/การ์ดเข้าร้านดูที่ `/console/shops/`
- test: `.venv/bin/python manage.py test shop console` (ทดสอบกับ Postgres ได้ด้วยการตั้ง `DATABASE_URL`)
- URL: `/` หน้าแอปร้าน · `/j/<token>` ลิงก์จาก QR การ์ด · `/shop/*` ร้านอาหาร · `/water-point/*` จุดแจกน้ำ · `/login/` · `/staff/*` dashboard/monitor/รายงาน · `/settlement/` · `/console/*` (Admin) · `/admin/` Django admin
- ตรวจ JS ใน template แบบเร็ว: ดึงหน้า HTML แล้ว `node --check` สคริปต์ inline (เครื่องนี้รัน headless Chromium ไม่ได้ ขาด libatk)
- prod (Render): `render.yaml` (web + Postgres, region singapore) · `build.sh` = pip + collectstatic + migrate + `ensure_admin` (สร้าง superuser จาก `DJANGO_SUPERUSER_USERNAME/PASSWORD`) · `DEBUG=0` ต้องมี `SECRET_KEY` (เปลี่ยนแล้วลิงก์/รหัสเข้าร้านทุกร้านเปลี่ยนตาม → ต้องพิมพ์การ์ดใหม่)
- ตรวจ prod config: `DEBUG=0 SECRET_KEY=x ALLOWED_HOSTS=localhost .venv/bin/python manage.py check --deploy` (เหลือแค่คำเตือน HSTS — ตั้ง `SECURE_HSTS_SECONDS` เมื่อพร้อม)
- dependency ใหม่ให้เลือกเวอร์ชันที่ออกมาแล้วอย่างน้อย 7 วัน (เช่น psycopg pin 3.3.9)
