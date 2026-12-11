"""Token, short code and QR-content rules.

PRIVACY: every random value comes from `secrets` (the OS CSPRNG). Nothing is sequential or derived
from a person, so a token says nothing about who received it.
"""
import re
import secrets

# Crockford-style Base32 without the look-alikes 0/O/1/I/L/U. 30 symbols -> 16 chars ~ 78 bits.
ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"
TOKEN_LEN = 16
SHORT_LEN = 8

QR_PREFIX = "WD30"
KIND_FOOD = "F"
KIND_WATER = "W"

_TOKEN_RE = re.compile(rf"^[{ALPHABET}]{{{TOKEN_LEN}}}$")
_SHORT_RE = re.compile(rf"^[{ALPHABET}]{{{SHORT_LEN}}}$")


def random_token(length=TOKEN_LEN):
    return "".join(secrets.choice(ALPHABET) for _ in range(length))


def short_code_of(token):
    """Short code printed on a coupon for hand entry: first 8 chars, `XXXX-XXXX`."""
    s = token[:SHORT_LEN]
    return f"{s[:4]}-{s[4:]}"


def normalize_code(text):
    """Upper-case and drop separators."""
    return re.sub(r"[\s\-_.]", "", (text or "").upper())


def is_token(s):
    return bool(_TOKEN_RE.match(s or ""))


def is_short(s):
    return bool(_SHORT_RE.match(s or ""))


def new_tokens(count, taken_tokens=(), taken_shorts=()):
    """`count` (token, short_code) pairs, unique against what already exists."""
    tokens, shorts = set(taken_tokens), set(taken_shorts)
    out = []
    while len(out) < count:
        t = random_token()
        sc = short_code_of(t)
        if t in tokens or sc in shorts:
            continue
        tokens.add(t)
        shorts.add(sc)
        out.append((t, sc))
    return out


def qr_content(kind, token):
    return f"{QR_PREFIX}|{kind}|{token}"


def parse_qr(text):
    """("F"|"W", token) for a WD30 QR · ("RAW", normalized) for typed text · (None, None) for a foreign QR."""
    text = (text or "").strip()
    if text.startswith(QR_PREFIX + "|"):
        parts = text.split("|")
        if len(parts) == 3 and parts[1] in (KIND_FOOD, KIND_WATER) and is_token(parts[2]):
            return parts[1], parts[2]
        return None, None
    if "|" in text or "://" in text:
        return None, None
    return "RAW", normalize_code(text)
