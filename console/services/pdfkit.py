"""PDF helpers (fpdf2 + HarfBuzz shaping so Thai vowels / tone marks sit right)."""
from pathlib import Path

from fpdf import FPDF

from console.services import qr

FONT_DIR = Path(__file__).resolve().parents[2] / "shop" / "static" / "common" / "fonts"
ORANGE = (194, 87, 12)
INK = (31, 26, 23)
MUTED = (120, 108, 98)
CUT = (150, 150, 150)

A4_W, A4_H = 210, 297


def new_pdf(title="", orientation="P"):
    pdf = FPDF(orientation=orientation, unit="mm", format="A4")
    pdf.add_font("plex", "", str(FONT_DIR / "IBMPlexSansThai-Regular.ttf"))
    pdf.add_font("plex", "B", str(FONT_DIR / "IBMPlexSansThai-Bold.ttf"))
    pdf.set_text_shaping(True)
    pdf.set_auto_page_break(False)
    pdf.set_margins(0, 0, 0)
    pdf.set_creator("coupon_web")
    if title:
        pdf.set_title(title)
    return pdf


def draw_qr(pdf, content, x, y, size):
    """A QR as vector rectangles (crisp at any zoom, scans reliably when printed); dark modules in one
    row are merged into runs."""
    matrix = qr.make(content).matrix
    n = len(matrix)
    border = 1
    cell = size / (n + 2 * border)
    pdf.set_fill_color(255, 255, 255)
    pdf.rect(x, y, size, size, style="F")
    pdf.set_fill_color(*INK)
    for r, row in enumerate(matrix):
        c = 0
        while c < n:
            if row[c]:
                start = c
                while c < n and row[c]:
                    c += 1
                pdf.rect(x + (start + border) * cell, y + (r + border) * cell,
                         (c - start) * cell + 0.01, cell + 0.01, style="F")
            else:
                c += 1


def text(pdf, x, y, s, size=10, bold=False, color=INK, w=0, align="L"):
    pdf.set_font("plex", "B" if bold else "", size)
    pdf.set_text_color(*color)
    pdf.set_xy(x, y)
    pdf.cell(w, size * 0.42, s, align=align)


def dashed_line(pdf, x1, y1, x2, y2, color=CUT, width=0.2, dash=1.5, gap=1.2):
    pdf.set_draw_color(*color)
    pdf.set_line_width(width)
    pdf.set_dash_pattern(dash=dash, gap=gap)
    pdf.line(x1, y1, x2, y2)
    pdf.set_dash_pattern()
