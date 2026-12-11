"""QR rendering (segno, pure Python)."""
import io

import segno


def make(content):
    # Error level M: survives a crease or a dirty card, still a small version.
    return segno.make_qr(content, error="m")


def svg(content, scale=8, border=2, dark="#1f1a17"):
    buf = io.BytesIO()
    make(content).save(buf, kind="svg", scale=scale, border=border, dark=dark, xmldecl=False, svgns=True, nl=False)
    return buf.getvalue().decode("utf-8")
