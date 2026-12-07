"""The Ask answer follows the language the question was asked in; no language is picked first (7 Dec 2026)."""
import re
from pathlib import Path

from api.routes import _reply_lang

UH = Path(__file__).resolve().parents[1].joinpath("web", "uh.html").read_text(encoding="utf-8")


def test_reply_follows_question_script():
    assert _reply_lang("Which tests are due this trimester?") == ""
    assert "(Telugu)" in _reply_lang("నాకు ఏ పరీక్షలు చేయాలి?")
    assert "(Tamil)" in _reply_lang("எந்த சோதனைகள் செய்ய வேண்டும்?")
    assert "(Hindi)" in _reply_lang("मुझे कौन से टेस्ट करवाने हैं?")   # left out before 7 Dec
    assert "(Kannada)" in _reply_lang("ಯಾವ ಪರೀಕ್ಷೆಗಳು?")


def test_script_beats_old_app_language_hint():
    assert "(Telugu)" in _reply_lang("నాకు ఏ పరీక్షలు?", "ta")
    assert "Tamil" in _reply_lang("tests?", "ta")          # an app from before 7 Dec still gets its language
    assert _reply_lang("tests?", "xx") == ""


def test_ask_sheet_has_no_language_row_until_listening():
    assert 'id="jolgw" hidden><span>Listening in</span>' in UH
    assert "w.hidden=!v" in UH                              # shown with the listening bar, hidden with it
    assert "<span>Language</span>" not in UH
    assert "...(ql?{lang:ql}:{})" in UH                    # the question's own script, not the chip
    assert re.search(r"const qLang=t=>", UH)
