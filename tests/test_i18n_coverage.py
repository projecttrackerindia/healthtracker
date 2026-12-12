"""Every word a family reads in the app and on the public pages has Tamil, Telugu and Hindi.

tools/i18n_check.py finds the English (markup, script strings, text built with values) and asks the real runtime
(web/i18n.js + web/i18n/<lang>.js, run in node) whether each one would be translated. A new screen that adds English
without adding its translations fails here, with the strings listed. To fix: write the translations in a JSON file
(English → [Tamil, Telugu, Hindi]) and run `python tools/i18n/addpack.py that.json`, then `python tools/compress.py`.
Only brand names, units, codes and demo names belong in tools/i18n_allow.txt.
"""
import re
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools" / "i18n"))
import i18n_check as C  # noqa: E402
import addpack  # noqa: E402

needs_node = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")


@needs_node
def test_every_string_has_tamil_telugu_and_hindi():
    r = C.report()
    msg = []
    for lang in C.LANGS:
        miss = r["missing"][lang]
        if miss:
            lines = [f"  {it.src}:{it.line}  {k!r}" for k, it in sorted(miss.items(), key=lambda kv: (kv[1].src, kv[1].line))[:40]]
            msg.append(f"{lang}: {len(miss)} missing\n" + "\n".join(lines))
    assert not msg, "Untranslated strings (python tools/i18n_check.py --list <lang>):\n" + "\n".join(msg)


@needs_node
def test_the_checker_sees_new_english_in_markup_scripts_and_built_text(tmp_path):
    page = tmp_path / "x.html"
    page.write_text("""<body><h1>Zorbly fresh heading</h1><input placeholder="Zorbly placeholder words">
<b data-noi18n>Zorbly private name</b>
<script>toast('Zorbly toast message');el.innerHTML=`<p>${n} zorbly things waiting</p><button aria-label="Zorbly close label">x</button>`;
q.classList.add('zorbly-class');fetch('/api/zorbly');const k={'Zorbly-Key':1};</script></body>""", encoding="utf-8")
    items = C.collect([page])
    keys = {it.key for it in items}
    assert {"Zorbly fresh heading", "Zorbly placeholder words", "Zorbly toast message", "{} zorbly things waiting", "Zorbly close label"} <= keys
    assert not any("private name" in k or "zorbly-class" in k or "/api/zorbly" in k or k == "Zorbly-Key" for k in keys)
    r = C.report(items)
    assert all(len(r["missing"][lang]) == 5 for lang in C.LANGS)


@needs_node
def test_a_translated_pattern_counts_and_an_untranslated_one_does_not(tmp_path):
    page = tmp_path / "y.html"
    page.write_text("<script>a.textContent=`${n} contacts`;b.textContent=`${n} zorbly widgets`</script>", encoding="utf-8")
    r = C.report(C.collect([page]))
    for lang in C.LANGS:
        assert list(r["missing"][lang]) == ["{} zorbly widgets"]


def test_pack_rules_are_well_formed_and_keep_their_slots():
    for lang in C.LANGS:
        _, _, table, rules, _ = addpack.read_pack(lang)
        assert table and rules
        for rx, rep in rules:
            assert rx.startswith("^") and rx.endswith("$"), rx
            groups = re.compile(rx).groups
            used = {int(n) for n in re.findall(r"\$(\d)", rep)}
            assert used <= set(range(1, groups + 1)), (lang, rx, rep)
        for k, v in table.items():
            assert isinstance(v, str) and v, (lang, k)


def test_addpack_turns_slots_into_rules():
    rx, rep = addpack.to_rule("{1} result{s} worth discussing with {~2}", "{~2}: {1}")
    assert re.match(rx, "3 results worth discussing with Asha") and rep == "$2: $1"
    rx, rep = addpack.to_rule("{#1} of {#2} done", "{#2}இல் {#1}")
    assert re.match(rx, "2 of 5 done") and not re.match(rx, "Proof of address done") and rep == "$2இல் $1"
    assert addpack.specificity("^Ask (.+?) to add it$") > addpack.specificity("^Ask (.+?)$")
    assert addpack.check({"{1} left": ["x", "{1} y", "z {2}"]}) == ["'{1} left' → 'z {2}'"]


def test_server_text_has_every_language_with_the_same_slots():
    """Push and reminder text the server writes in the person's language (Settings > Language)."""
    from api import inbox, reminders, rxlang

    tables = {"reminders.SAY": reminders.SAY, "reminders.ZONE_SAY": reminders.ZONE_SAY, "inbox._LOCK_SAY": inbox._LOCK_SAY}
    for name, t in tables.items():
        for lang in ("ta", "te", "hi"):
            assert lang in t, f"{name} has no {lang}"
            assert set(t[lang]) == set(t["en"]), f"{name}[{lang}] keys differ"
            for k, v in t["en"].items():
                want = sorted(re.findall(r"\{\w+\}", str(v)))
                assert sorted(re.findall(r"\{\w+\}", str(t[lang][k]))) == want, f"{name}[{lang}][{k}]"
    for name in dir(rxlang):
        t = getattr(rxlang, name)
        if isinstance(t, dict) and "ta" in t and "en" in t and isinstance(t["en"], (dict, list)):
            for lang in ("ta", "te", "hi"):
                assert lang in t and len(t[lang]) == len(t["en"]), f"rxlang.{name}[{lang}]"
    assert reminders._say("hi", "due_own", t="08:30", first="Amma") != reminders._say("en", "due_own", t="08:30", first="Amma")
