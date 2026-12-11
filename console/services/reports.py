"""Delivery reports: a summary of every shop / water point plus per-shop detail
(sets delivered per hour and per scanning device), as PDF and Excel.

Counts only successful scans (result OK). No personal data: shops, devices ("เครื่อง 3"),
times and counts only.
"""
import io
from collections import defaultdict

from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from console.services import pdfkit as pk, stats
from shop.models import EventSetting, Redemption, Shop, ShopDevice
from shop.services.access import ONLINE_WINDOW

FOOD_UNIT, WATER_UNIT = "ชุด", "ขวด"
DT = "%d/%m/%Y %H:%M"


def _t(dt, fmt="%H:%M"):
    return timezone.localtime(dt).strftime(fmt) if dt else None


def build(kind=Shop.FOOD, code=""):
    """Everything both file formats need, computed once."""
    rk = Redemption.FOOD if kind == Shop.FOOD else Redemption.WATER
    unit = FOOD_UNIT if kind == Shop.FOOD else WATER_UNIT
    base = stats.shop_rows(kind)
    if code:
        base = [r for r in base if r["code"] == code]
    ids = [r["id"] for r in base]

    s = EventSetting.get()
    open_h = timezone.localtime(s.scan_open_at).hour
    close_dt = timezone.localtime(s.scan_close_at)
    close_h = close_dt.hour - (1 if close_dt.minute == 0 and close_dt.hour > open_h else 0)

    hourly = defaultdict(lambda: defaultdict(int))          # shop_id -> hour -> n
    per_dev = defaultdict(lambda: defaultdict(lambda: {"ok": 0, "first": None, "last": None}))
    first, last = {}, {}
    hours_seen = set()
    qs = Redemption.objects.filter(kind=rk, result="OK", shop_id__in=ids).values_list("shop_id", "device_id", "created_at")
    for shop_id, dev_id, at in qs.iterator():
        h = timezone.localtime(at).hour
        hours_seen.add(h)
        hourly[shop_id][h] += 1
        d = per_dev[shop_id][dev_id]
        d["ok"] += 1
        d["first"] = at if d["first"] is None or at < d["first"] else d["first"]
        d["last"] = at if d["last"] is None or at > d["last"] else d["last"]
        if shop_id not in first or at < first[shop_id]:
            first[shop_id] = at
        if shop_id not in last or at > last[shop_id]:
            last[shop_id] = at
    lo = min([open_h] + list(hours_seen))
    hi = max([close_h] + list(hours_seen))
    hours = list(range(lo, hi + 1))

    since = timezone.now() - ONLINE_WINDOW
    devs = defaultdict(list)
    for d in ShopDevice.objects.filter(shop_id__in=ids).order_by("shop_id", "id"):
        devs[d.shop_id].append(d)

    rows = []
    for r in base:
        sid = r["id"]
        dev_rows = []
        known = set()
        for d in devs[sid]:
            known.add(d.id)
            u = per_dev[sid].get(d.id)
            if d.revoked and not u:
                continue          # a phone that was removed and never scanned is just noise
            status = "ถูกตัดออก" if d.revoked else ("ออนไลน์" if d.last_seen_at >= since else "เข้าระบบอยู่")
            dev_rows.append({"label": d.device_label, "ok": u["ok"] if u else 0, "first": _t(u["first"]) if u else None,
                             "last": _t(u["last"]) if u else None, "status": status})
        for dev_id, u in per_dev[sid].items():
            if dev_id not in known:   # scans recorded without a device (backfill)
                dev_rows.append({"label": "ไม่ระบุเครื่อง", "ok": u["ok"], "first": _t(u["first"]),
                                 "last": _t(u["last"]), "status": "—"})
        rows.append({
            "id": sid, "code": r["code"], "name": r["name"], "zone": r["zone"], "status": r["status"],
            "target": r["target"] or None, "ok": r["ok"], "pct": r["pct"],
            "dev_used": sum(1 for d in dev_rows if d["ok"]),
            "dev_in": sum(1 for d in devs[sid] if not d.revoked), "dev_online": r["online"],
            "first_at": _t(first.get(sid), DT), "last_at": _t(last.get(sid), DT),
            "hourly": [hourly[sid].get(h, 0) for h in hours], "devices": dev_rows,
        })
    target = sum(r["target"] or 0 for r in rows)
    ok = sum(r["ok"] for r in rows)
    total = {"code": "รวม", "name": f"{len(rows)} แห่ง", "zone": "", "target": target or None, "ok": ok,
             "pct": round(ok * 100 / target, 1) if target else None,
             "dev_used": sum(r["dev_used"] for r in rows), "dev_in": sum(r["dev_in"] for r in rows),
             "dev_online": sum(r["dev_online"] for r in rows),
             "first_at": _t(min(first.values(), default=None), DT),
             "last_at": _t(max(last.values(), default=None), DT),
             "hourly": [sum(r["hourly"][i] for r in rows) for i in range(len(hours))]}
    return {"kind": kind, "unit": unit, "code": code, "rows": rows, "total": total,
            "hours": [f"{h:02d}:00" for h in hours], "event": s.event_name,
            "issued": timezone.localtime().strftime("%d/%m/%Y %H:%M"),
            "title": ("รายงานการส่งมอบอาหาร" if kind == Shop.FOOD else "รายงานการแจกน้ำดื่ม"),
            "place": "ร้าน" if kind == Shop.FOOD else "จุด"}


def summary_cols(rep):
    """(key, header, PDF width mm, align)."""
    u, p = rep["unit"], rep["place"]
    return [("code", f"รหัส{p}", 16, "L"), ("name", f"ชื่อ{p}", 54, "L"), ("zone", "โซน", 20, "L"),
            ("target", f"เป้า ({u})", 20, "R"), ("ok", "สแกนคูปอง (ใบ)", 24, "R"), ("pct", "%", 15, "R"),
            ("dev_used", "เครื่องที่สแกน", 22, "R"), ("dev_in", "เข้าระบบอยู่", 20, "R"),
            ("dev_online", "ออนไลน์", 17, "R"), ("first_at", "สแกนแรก", 30, "R"), ("last_at", "สแกนล่าสุด", 30, "R")]


def _cell(v, key=""):
    if v is None or v == "":
        return "—" if key not in ("zone", "name") else ""
    if key == "pct":
        return f"{v:.1f}"
    return f"{v:,}" if isinstance(v, int) else str(v)


# ------------------------------------------------------------------ PDF
HEAD = (11, 48, 112)       # navy, the logo's dark tone
SHADE = (238, 243, 252)


def pdf(rep):
    doc = pk.new_pdf(title=rep["title"], orientation="L")
    x0, W, bottom = 10, 277, 198
    page = [0]
    scope = f"{rep['place']} {rep['code']}" if rep["code"] else f"ทุก{rep['place']}"

    def top(sub):
        doc.add_page()
        page[0] += 1
        pk.text(doc, x0, 9, f"{rep['title']} · {rep['event']}", size=14, bold=True)
        pk.text(doc, x0, 16, f"{sub} · {scope} · ออกเมื่อ {rep['issued']} · "
                             f"นับเฉพาะการสแกนที่ส่งมอบสำเร็จ (ซ้ำ/ไม่ผ่าน ไม่นับ) · ไม่มีข้อมูลบุคคล",
                size=8, color=pk.MUTED)
        pk.text(doc, x0, 16, f"หน้า {page[0]}", size=8, color=pk.MUTED, w=W, align="R")
        return 23

    def header_row(cols, y):
        doc.set_fill_color(*HEAD)
        doc.rect(x0, y, sum(c[2] for c in cols), 7, style="F")
        x = x0
        for _, label, w, al in cols:
            pk.text(doc, x + 1.2, y + 1.4, label, size=8.5, bold=True, color=(255, 255, 255), w=w - 2.4, align=al)
            x += w
        return y + 8.5

    def data_row(cols, r, y, bold=False, shade=False, h=6.2):
        if shade:
            doc.set_fill_color(*SHADE)
            doc.rect(x0, y - 0.9, sum(c[2] for c in cols), h, style="F")
        x = x0
        for key, _, w, al in cols:
            pk.text(doc, x + 1.2, y, _cell(r.get(key), key), size=8.5, bold=bold, w=w - 2.4, align=al)
            x += w

    # 1) summary of every shop
    cols = summary_cols(rep)
    y = header_row(cols, top("สรุป"))
    for i, r in enumerate(rep["rows"]):
        if y > bottom:
            y = header_row(cols, top("สรุป (ต่อ)"))
        data_row(cols, r, y, shade=i % 2 == 1)
        y += 6.2
    if not rep["code"]:
        if y > bottom:
            y = header_row(cols, top("สรุป (ต่อ)"))
        doc.set_draw_color(*pk.INK)
        doc.set_line_width(0.3)
        doc.line(x0, y - 1, x0 + sum(c[2] for c in cols), y - 1)
        data_row(cols, rep["total"], y + 0.4, bold=True)
        y += 8
        y = _hour_table(doc, rep, "รวมทุก" + rep["place"] + " รายชั่วโมง", rep["total"]["hourly"], x0, y + 4, W,
                        top, bottom)

    # 2) detail per shop: sets per hour + per device
    y = top("รายละเอียดราย" + rep["place"])
    for r in rep["rows"]:
        need = 36 + 5.4 * max(1, len(r["devices"]))
        if y + need > bottom + 8:
            y = top("รายละเอียดราย" + rep["place"] + " (ต่อ)")
        doc.set_fill_color(*SHADE)
        doc.rect(x0, y, W, 7.5, style="F")
        pk.text(doc, x0 + 2, y + 1.6, f"{r['code']}  {r['name']}", size=10, bold=True)
        pk.text(doc, x0 + 2, y + 9,
                f"โซน {r['zone'] or '—'} · เป้า {_cell(r['target'])} · ส่งมอบ {r['ok']:,} {rep['unit']}"
                f"{' (' + _cell(r['pct'], 'pct') + '%)' if r['pct'] is not None else ''} · "
                f"เครื่องที่สแกน {r['dev_used']} · เข้าระบบอยู่ {r['dev_in']} (ออนไลน์ {r['dev_online']}) · "
                f"สแกนแรก {r['first_at'] or '—'} · ล่าสุด {r['last_at'] or '—'}",
                size=8, color=pk.MUTED)
        y = _hours_row(doc, rep, r["hourly"], x0, y + 15, W)
        # devices
        dcols = [("label", "เครื่อง", 40, "L"), ("ok", f"ส่งมอบ ({rep['unit']})", 28, "R"),
                 ("first", "สแกนแรก", 24, "R"), ("last", "สแกนล่าสุด", 24, "R"), ("status", "สถานะตอนนี้", 30, "L")]
        x = x0
        for _, label, w, al in dcols:
            pk.text(doc, x + 1.2, y, label, size=7.5, bold=True, color=pk.MUTED, w=w - 2.4, align=al)
            x += w
        y += 5
        if not r["devices"]:
            pk.text(doc, x0 + 1.2, y, "ยังไม่มีเครื่องเข้าระบบ", size=8, color=pk.MUTED)
            y += 5.4
        for d in r["devices"]:
            x = x0
            for key, _, w, al in dcols:
                pk.text(doc, x + 1.2, y, _cell(d.get(key), key), size=8, w=w - 2.4, align=al)
                x += w
            y += 5.4
        y += 4
    return bytes(doc.output())


def _hours_row(doc, rep, counts, x0, y, W):
    n = len(rep["hours"])
    lw = 24
    cw = min(18, (W - lw - 16) / max(1, n))
    doc.set_draw_color(205, 212, 225)
    doc.set_line_width(0.2)
    pk.text(doc, x0 + 1.2, y + 0.8, "เวลา", size=7.5, bold=True, color=pk.MUTED)
    pk.text(doc, x0 + 1.2, y + 6.4, f"{rep['unit']}/ชม.", size=8, bold=True)
    for i, h in enumerate(rep["hours"]):
        x = x0 + lw + i * cw
        doc.rect(x, y, cw, 11)
        pk.text(doc, x, y + 0.8, h[:2] + "–" + f"{(int(h[:2]) + 1) % 24:02d}", size=7, color=pk.MUTED, w=cw, align="C")
        pk.text(doc, x, y + 5.8, _cell(counts[i]) if counts[i] else "·", size=8.5, bold=bool(counts[i]), w=cw,
                align="C")
    x = x0 + lw + n * cw
    pk.text(doc, x + 2, y + 5.8, f"= {sum(counts):,}", size=8.5, bold=True)
    return y + 14


def _hour_table(doc, rep, title, counts, x0, y, W, top, bottom):
    if y + 20 > bottom:
        y = top("สรุป (ต่อ)")
    pk.text(doc, x0, y, title, size=10, bold=True)
    return _hours_row(doc, rep, counts, x0, y + 6, W)


# ------------------------------------------------------------------ Excel
def xlsx(rep):
    wb = Workbook()
    thin = Side(style="thin", color="C9D3E6")
    grid = Border(left=thin, right=thin, top=thin, bottom=thin)
    head_fill = PatternFill("solid", fgColor="0B3070")
    head_font = Font(bold=True, color="FFFFFF")
    bold = Font(bold=True)
    note_font = Font(italic=True, color="78706A", size=9)

    def sheet(ws, title_line, headers, rows, widths, total=None):
        ws.append([title_line])
        ws["A1"].font = Font(bold=True, size=13)
        ws.append([f"ออกเมื่อ {rep['issued']} · นับเฉพาะการสแกนที่ส่งมอบสำเร็จ · ไม่มีข้อมูลบุคคล"])
        ws["A2"].font = note_font
        ws.append([])
        ws.append(headers)
        for c in ws[4]:
            c.fill, c.font, c.border = head_fill, head_font, grid
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        for row in rows:
            ws.append(row)
            for c in ws[ws.max_row]:
                c.border = grid
        if total:
            ws.append(total)
            for c in ws[ws.max_row]:
                c.font, c.border = bold, grid
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.freeze_panes = "C5"
        ws.auto_filter.ref = f"A4:{get_column_letter(len(headers))}{4 + len(rows)}"

    u, p = rep["unit"], rep["place"]
    ws = wb.active
    ws.title = "สรุปทุก" + p if not rep["code"] else "สรุป"
    cols = summary_cols(rep)
    keys = [c[0] for c in cols]
    t = rep["total"]
    sheet(ws, f"{rep['title']} · {rep['event']}", [c[1] for c in cols],
          [[r.get(k) for k in keys] for r in rep["rows"]],
          [10, 34, 12, 11, 13, 8, 13, 12, 10, 17, 17],
          total=None if rep["code"] else [t.get(k) for k in keys])
    for row in ws.iter_rows(min_row=5, min_col=keys.index("pct") + 1, max_col=keys.index("pct") + 1):
        for c in row:
            c.number_format = "0.0"

    ws = wb.create_sheet("ราย" + p + "รายชั่วโมง")
    sheet(ws, f"ส่งมอบราย{p} แยกรายชั่วโมง ({u})", [f"รหัส{p}", f"ชื่อ{p}", "โซน"] + rep["hours"] + ["รวม"],
          [[r["code"], r["name"], r["zone"]] + r["hourly"] + [r["ok"]] for r in rep["rows"]],
          [10, 34, 12] + [8] * len(rep["hours"]) + [10],
          total=None if rep["code"] else ["รวม", "", ""] + t["hourly"] + [t["ok"]])

    ws = wb.create_sheet("รายเครื่อง")
    drows = [[r["code"], r["name"], d["label"], d["ok"], d["first"], d["last"], d["status"]]
             for r in rep["rows"] for d in r["devices"]]
    sheet(ws, f"เครื่องที่ใช้สแกนของแต่ละ{p}", [f"รหัส{p}", f"ชื่อ{p}", "เครื่อง", f"ส่งมอบ ({u})", "สแกนแรก",
                                                "สแกนล่าสุด", "สถานะตอนนี้"],
          drows, [10, 34, 16, 12, 10, 11, 14])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
