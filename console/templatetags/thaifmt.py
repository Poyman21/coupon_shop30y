"""Thai date formatting for templates."""
from django import template
from django.utils import timezone

register = template.Library()

MONTHS = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."]


def _date_th(dt):
    return f"{dt.day} {MONTHS[dt.month - 1]} {dt.year + 543}"


@register.filter
def th_window(start, end):
    """'12 ธ.ค. 2569 08:00–20:00', or two full dates when the days differ."""
    if not (start and end):
        return "—"
    s, e = timezone.localtime(start), timezone.localtime(end)
    if s.date() == e.date():
        return f"{_date_th(s)} {s:%H:%M}–{e:%H:%M}"
    return f"{_date_th(s)} {s:%H:%M} – {_date_th(e)} {e:%H:%M}"
