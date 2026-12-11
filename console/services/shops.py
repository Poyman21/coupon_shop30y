"""Shop login links / codes as the console shows them, and printable join cards (PDF).

Links are absolute URLs on the site the admin is using (`origin`, e.g. https://xxx.onrender.com), so
the card QR opens the same deployment. The codes themselves come from shop.services.access.
"""
from console.models import log
from console.services import pdfkit as pk
from shop.models import Shop
from shop.services import access


def login_url(shop, origin):
    p = access.login_path(shop)
    return origin + p if p else None


def manual_url(kind, origin):
    return origin + access.JOIN[kind]


def issue(shop, actor):
    """New code + link for one shop; every logged-in device of it is logged out."""
    n = shop.devices.filter(revoked=False).count()
    code = access.issue_code(shop)
    log(actor, "SHOP_CODE", shop.code, f"ออกรหัส + ลิงก์ใหม่ (v{shop.access_code_version}) · เครื่องเดิมหลุด {n}")
    return code


def issued_shops(actor, qs=None):
    """Shops in order, issuing a code to any that has none yet (printing never changes an existing code)."""
    shops = list((qs if qs is not None else Shop.objects.all()).order_by("kind", "code"))
    for sh in shops:
        if not access.is_issued(sh):
            issue(sh, actor)
    return shops


# ------------------------------------------------------------------ join cards PDF
CARD_W, CARD_H = 95.0, 138.0
LAYOUTS = {"4": "4 ใบ / A4 (ตัดแจก)", "1": "1 ใบ / A4 (ตัวใหญ่ ตั้งโต๊ะ)"}


def cards_pdf(shops, event_name, origin, layout="4"):
    """Join cards: each card's QR is that shop's login link.

    layout "4": 4 cards per A4 with cut lines · "1": one card per A4, scaled up to fill the page.
    """
    from fpdf.drawing_primitives import Transform
    pdf = pk.new_pdf(title=f"การ์ดเข้าร้าน · {event_name}")
    if layout == "1":
        m = 10.0
        sc = min((pk.A4_W - 2 * m) / CARD_W, (pk.A4_H - 2 * m) / CARD_H)
        ox, oy = (pk.A4_W - CARD_W * sc) / 2, (pk.A4_H - CARD_H * sc) / 2
        for shop in shops:
            pdf.add_page()
            with pdf.transform(Transform.scaling(sc, sc).translate(ox, oy)):
                pdf.set_draw_color(*pk.CUT)
                pdf.set_line_width(0.2)
                pdf.rect(0, 0, CARD_W, CARD_H, round_corners=True, corner_radius=4)
                _card(pdf, 0, 0, CARD_W, CARD_H, shop, event_name, origin)
        return bytes(pdf.output())
    cw, ch = CARD_W, CARD_H
    x0, y0 = (pk.A4_W - 2 * cw) / 2, (pk.A4_H - 2 * ch) / 2
    for i, shop in enumerate(shops):
        if i % 4 == 0:
            pdf.add_page()
            for k in range(3):
                pk.dashed_line(pdf, x0 + k * cw, y0, x0 + k * cw, y0 + 2 * ch)
                pk.dashed_line(pdf, x0, y0 + k * ch, x0 + 2 * cw, y0 + k * ch)
        _card(pdf, x0 + (i % 2) * cw, y0 + ((i % 4) // 2) * ch, cw, ch, shop, event_name, origin)
    return bytes(pdf.output())


def _card(pdf, x, y, w, h, shop, event_name, origin):
    m = 6
    iw = w - 2 * m
    pdf.set_fill_color(*pk.ORANGE)
    pdf.rect(x + m, y + m, iw, 22, style="F", round_corners=True, corner_radius=3)
    kind_th = "การ์ดเข้าแอปร้านอาหาร" if shop.is_food else "การ์ดเข้าแอปจุดแจกน้ำ"
    pk.text(pdf, x + m + 4, y + m + 3, event_name, size=8, color=(255, 255, 255), w=iw - 8)
    pk.text(pdf, x + m + 4, y + m + 9.5, kind_th, size=13, bold=True, color=(255, 255, 255), w=iw - 8)
    pk.text(pdf, x + m, y + 33, f"{shop.code} · โซน {shop.zone or '-'}", size=10, color=pk.MUTED, w=iw, align="C")
    pk.text(pdf, x + m, y + 39, shop.name, size=15, bold=True, w=iw, align="C")
    qs = 56
    pk.draw_qr(pdf, login_url(shop, origin), x + (w - qs) / 2, y + 48, qs)
    pk.text(pdf, x + m, y + 105.5, "สแกน QR ด้วยกล้องมือถือ → เข้าแอปร้านได้ทันที", size=8.5, bold=True, w=iw, align="C")
    pk.text(pdf, x + m, y + 111, "สแกนไม่ได้: เปิด " + manual_url(shop.kind, origin).replace("https://", "").replace("http://", ""),
            size=7, color=pk.MUTED, w=iw, align="C")
    pk.text(pdf, x + m, y + 115, f"กรอก {shop.code}  ·  {access.pretty_code(access.current_code(shop))}", size=12,
            bold=True, w=iw, align="C")
    lines = ["ใช้ได้หลายเครื่อง ยอดรวมเป็นของร้านเดียว",
             "เก็บการ์ดนี้เป็นความลับ · เปลี่ยนรหัสแล้วการ์ดเดิมใช้ไม่ได้"]
    for k, t in enumerate(lines):
        pk.text(pdf, x + m, y + 122.5 + k * 4.2, t, size=7, color=pk.MUTED, w=iw, align="C")
