#!/usr/bin/env python3
"""Add translations to the app's language packs (web/i18n/{ta,te,hi}.js).

    python tools/i18n/addpack.py new.json [more.json …]

Each file is a JSON object: English → [Tamil, Telugu, Hindi]. The English is written the way tools/i18n_check.py
shows it. Text built with values in it is written with numbered slots, and the translation puts the same slots where
they belong in that language:

    "{1} confirmed your visit":       ["{1} உங்கள் வருகையை உறுதிசெய்தார்", "…", "…"]
    "{1} result{s} worth discussing": [...]   ← {s} is a plural ending glued to a word: "result" / "results"

A slot becomes a pattern rule ("^(.+?) confirmed your visit$" → "$1 உங்கள் …"); the runtime translates the value in
a slot too when its table knows it. Plain strings go in the table as they are. A line already translated is left alone,
so running a file twice changes nothing. After adding, run tools/compress.py on the three packs (or the test suite says so).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LANGS = ("ta", "te", "hi")
SLOT = re.compile(r"\{([#~]?\d+|s)\}")


def js_escape(s: str) -> str:
    return re.sub(r"([\\^$.|?*+()\[\]{}/])", r"\\\1", s)


def to_rule(key: str, val: str) -> tuple[str, str]:
    """'{1} result{s} worth discussing' → ('^(.+?) result\\w{0,3} worth discussing$', '$1 …')."""
    out, pos, order = ["^"], 0, []
    for m in SLOT.finditer(key):
        out.append(js_escape(key[pos:m.start()]))
        g = m.group(1)
        if g == "s":
            out.append(r"\w{0,3}")
        elif g.startswith("#"):                       # {#1}: a number only, for short patterns like "{#1} of {#2}"
            out.append(r"(\d[\d,.]*)")
            order.append(int(g[1:]))
        elif g.startswith("~"):                       # {~1}: a short name or date, never a sentence ("for {~1}")
            out.append(r"([^!?:;·]{1,40}?)")
            order.append(int(g[1:]))
        else:
            out.append("(.+?)")
            order.append(int(g))
        pos = m.end()
    out.append(js_escape(key[pos:]) + "$")
    # the runtime numbers groups left to right; the translation may use them in any order
    num = {n: i + 1 for i, n in enumerate(order)}
    rep = re.sub(r"\{[#~]?(\d+)\}", lambda m: "$" + str(num.get(int(m.group(1)), m.group(1))), val)
    rep = rep.replace("{s}", "")
    return "".join(out), rep


def specificity(rx: str) -> int:
    """How much fixed text a pattern has: "^Ask (.+?) to add it$" beats "^Ask (.+?)$", so it must be tried first."""
    return len(re.sub(r"\((?:[^()\\]|\\.)*\)|\\w\{0,3\}|\\.|[\^$]", "", rx))


def read_pack(lang: str):
    p = ROOT / "web" / "i18n" / f"{lang}.js"
    s = p.read_text(encoding="utf-8")
    head, _, rest = s.partition(f'UHL_PACK("{lang}",')
    dec = json.JSONDecoder()
    table, i = dec.raw_decode(rest)
    rules = []
    j = i
    while rest[j] in " ,\n":
        j += 1
    if rest[j] == "[":
        rules, j = dec.raw_decode(rest, j)
    k = rest.find(";", j)
    tail = rest[k + 1:].lstrip("\n") if k >= 0 else ""      # later UHL_PACK blocks other work appended: kept as they are
    return p, head, table, rules, tail


def write_pack(p: Path, head: str, lang: str, table: dict, rules: list, tail: str = "") -> None:
    body = json.dumps(table, ensure_ascii=False, separators=(",", ":"))
    rb = json.dumps(rules, ensure_ascii=False)
    p.write_text(f'{head}UHL_PACK("{lang}",{body},{rb});\n' + tail, encoding="utf-8")


def add(entries: dict, only_missing: dict | None = None) -> dict:
    """Merge entries into the packs. only_missing (lang → set of keys) limits each language to what it lacks."""
    counts = {}
    for li, lang in enumerate(LANGS):
        p, head, table, rules, tail = read_pack(lang)
        have = {r[0] for r in rules}
        n = 0
        for key, vals in entries.items():
            if not isinstance(vals, list) or len(vals) != 3 or not vals[li]:
                continue
            if only_missing is not None and key not in only_missing.get(lang, set()):
                continue
            v = vals[li]
            if SLOT.search(key):
                rx, rep = to_rule(key, v)
                if rx not in have:
                    rules.append([rx, rep])
                    have.add(rx)
                    n += 1
            elif key not in table:
                table[key] = v
                n += 1
        rules.sort(key=lambda r: -specificity(r[0]))      # stable: the most specific pattern is tried first
        write_pack(p, head, lang, table, rules, tail)
        counts[lang] = n
    return counts


def check(entries: dict) -> list[str]:
    """Every slot in a translation must exist in the English."""
    bad = []
    for k, vals in entries.items():
        want = sorted(set(re.findall(r"\{[#~]?(\d+)\}", k)))
        for v in vals:
            got = sorted(set(re.findall(r"\{[#~]?(\d+)\}", v)))
            if not set(got) <= set(want):             # a translation may leave out a value (a pronoun), never invent one
                bad.append(f"{k!r} → {v!r}")
    return bad


def main(argv: list[str]) -> int:
    entries: dict = {}
    for f in argv:
        entries.update(json.loads(Path(f).read_text(encoding="utf-8")))
    bad = check(entries)
    if bad:
        print("slots differ:\n  " + "\n  ".join(bad))
        return 1
    print(add(entries))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
