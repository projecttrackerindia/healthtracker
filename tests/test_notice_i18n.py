"""Notifications in Tamil, Telugu and Hindi: every text the server sends has a translation with the same slots.

Run: python -m pytest -q tests/test_notice_i18n.py
"""
import ast
import json
import re
from pathlib import Path

from api.notice_i18n import LANGS, tr

ROOT = Path(__file__).resolve().parents[1]
TABLE = json.loads((ROOT / "api" / "data" / "notice_i18n.json").read_text(encoding="utf-8"))
SLOT = re.compile(r"\{(\d)\}")


def _templates():
    """Every literal or f-string title/body passed to notify() in api/, with {} for each value."""
    out = {}
    for p in sorted((ROOT / "api").glob("*.py")):
        tree = ast.parse(p.read_text(encoding="utf-8"))
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", "")) == "notify":
                for a in n.args[3:5]:
                    if isinstance(a, ast.Constant) and isinstance(a.value, str):
                        s = a.value
                    elif isinstance(a, ast.JoinedStr):
                        s = "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in a.values)
                    else:
                        continue
                    out.setdefault(s, f"{p.name}:{n.lineno}")
    return out


def _numbered(s: str) -> str:
    i = iter(range(1, 10))
    return re.sub(r"\{\}", lambda _: "{%d}" % next(i), s)


def test_every_translation_keeps_the_slots():
    for en, tr_ in TABLE.items():
        assert len(tr_) == len(LANGS), en
        want = sorted(SLOT.findall(en))
        for lang, t in zip(LANGS, tr_):
            assert t.strip(), (lang, en)
            # a slot may be left out only where the language has no use for it (the English plural "s" in unit{2})
            assert set(SLOT.findall(t)) <= set(want) and len(set(want) - set(SLOT.findall(t))) <= (1 if "unit{2}" in en else 0), (lang, en, t)


def test_every_notification_text_is_translated():
    missing = []
    for s, where in _templates().items():
        if not re.sub(r"\{\}|[\s·:.,\-]", "", s):      # only values and punctuation ("{} · {}"): nothing to translate
            continue
        if _numbered(s) not in TABLE:
            missing.append(f"{where}  {s!r}")
    assert not missing, "Add these to api/data/notice_i18n.json:\n" + "\n".join(missing)


def test_values_go_back_in_the_right_places():
    assert tr("Booked · Dr S. Anand", "ta") == "முன்பதிவு ஆனது · Dr S. Anand"
    assert tr("₹500 refund sent", "hi") == "₹500 रिफ़ंड भेजा गया"
    assert tr("Lotus Clinic cancelled the camp on 14 Dec. Thank you for offering.", "te").startswith("14 Dec నాటి శిబిరాన్ని Lotus Clinic")
    assert tr("Booked · Dr S. Anand", "en") == "Booked · Dr S. Anand"
    assert tr("Something new the table has never seen", "ta") == "Something new the table has never seen"
