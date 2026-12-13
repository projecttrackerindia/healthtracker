"""Notification titles and bodies in the reader's language (Tamil, Telugu, Hindi).

The server writes every notice once, in English, with names, amounts and dates filled in. This turns it into the
reader's language when it is shown in the bell (/api/v2/inbox) and when it goes out as a phone push, using the
phrase table in api/data/notice_i18n.json: each English template has {1}, {2}… where the server's values go, and
each translation puts those same values back, in whatever order its grammar needs. A text with no template stays
English, so a new message never breaks; tests/test_notice_i18n.py says which ones are still missing.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

LANGS = ("ta", "te", "hi")
_FILE = Path(__file__).resolve().parent / "data" / "notice_i18n.json"
_SLOT = re.compile(r"\{(\d)\}")


@lru_cache(maxsize=1)
def _table() -> list[tuple[re.Pattern, list[int], dict[str, str]]]:
    rows = []
    for en, tr in json.loads(_FILE.read_text(encoding="utf-8")).items():
        order = [int(n) for n in _SLOT.findall(en)]
        parts = _SLOT.split(en)
        # literal text, then a slot, then literal…; slots match lazily so the literal text around them anchors it
        rx = "".join(re.escape(p) if i % 2 == 0 else "(.+?)" for i, p in enumerate(parts))
        rows.append((re.compile("^" + rx + "$", re.S), order, dict(zip(LANGS, tr))))
    # longer templates first, so "Refund of ₹{1} sent · {2}" wins over anything shorter that also fits
    rows.sort(key=lambda r: -len(r[0].pattern))
    return rows


def tr(text: str, lang: str) -> str:
    """`text` in `lang`, or unchanged when the language is English or no template fits."""
    if not text or lang not in LANGS:
        return text
    for rx, order, langs in _table():
        m = rx.match(text)
        if not m:
            continue
        vals = dict(zip(order, m.groups()))
        out = langs.get(lang) or ""
        return _SLOT.sub(lambda s: vals.get(int(s.group(1)), ""), out) if out else text
    return text


def user_lang(db, user_id: str) -> str:
    if not user_id:
        return "en"
    from .models import User
    u = db.get(User, user_id)
    return (getattr(u, "lang", "") or "en") if u else "en"
