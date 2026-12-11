"""CSV read / write helpers shared by import and export.

PRIVACY: export builds every row from an explicit column whitelist; import refuses any file whose
header has a personal column (employee_id / name / manager / department ...).
"""
import csv
import hashlib
import io
import re

FORBIDDEN_COLUMNS = {
    "employee_id", "employeeid", "emp_id", "empid", "employee", "staff_id",
    "name", "full_name", "first_name", "last_name", "surname", "nickname",
    "manager", "manager_name", "supervisor", "department", "dept", "section",
    "email", "phone", "mobile", "id_card", "citizen_id",
    "รหัสพนักงาน", "ชื่อ", "ชื่อพนักงาน", "นามสกุล", "หัวหน้า", "หัวหน้างาน", "แผนก", "ฝ่าย",
}


def norm_header(h):
    return re.sub(r"[\s\-]+", "_", (h or "").strip().lstrip("\ufeff").lower())


def read_csv(data):
    """bytes -> (normalised headers, rows as dicts keyed by normalised header). Strips the BOM."""
    reader = csv.reader(io.StringIO(data.decode("utf-8-sig")))
    try:
        headers = [norm_header(h) for h in next(reader)]
    except StopIteration:
        return [], []
    rows = [{h: (raw[i].strip() if i < len(raw) else "") for i, h in enumerate(headers)}
            for raw in reader if any(c.strip() for c in raw)]
    return headers, rows


def write_csv(rows, columns):
    """rows -> UTF-8 (with BOM, so Excel shows Thai) bytes, picking ONLY `columns` from each row."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(columns)
    for r in rows:
        w.writerow(["" if r.get(c) is None else r.get(c) for c in columns])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def iso(dt):
    return dt.isoformat(timespec="seconds")


def sha256(data):
    return hashlib.sha256(data).hexdigest()
