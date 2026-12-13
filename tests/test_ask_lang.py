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


FOOD = Path(__file__).resolve().parents[1].joinpath("web", "food.js").read_text(encoding="utf-8")


def test_no_questions_the_app_can_answer_itself():
    # Ask follows Simple mode instead of its own "For my parents" switch
    assert "For my parents: simple answers" not in UH
    assert "simple=AIS||!!smLang()" in UH
    # the speaker reads its own answer
    assert 'data-onclick="aiSayHere(this)"' in UH
    # neither add-a-file sheet asks "report or prescription"
    assert "Report or other paper</button>" not in UH and "['report','Report or other paper']" not in UH
    assert UH.count("kind='auto'") == 2
    assert "r.doc==='prescription'" in UH
    # no tab bar since the stage 1 shell: no "Your tabs" or "Not in your tab bar" rows
    rows = FOOD[FOOD.index("function foodYouRows()"):]
    rows = rows[:rows.index("\n}\n")]
    assert "Your tabs" not in rows and "tab bar'" not in rows and "Diet mode" in rows
    assert "openYourTabs()'" not in FOOD.replace("function openYourTabs()", "")   # nothing opens the old page


def test_auto_type_from_the_paper(tmp_path):
    from api import ai
    rx = ai.analyze("auto", None, "text/plain", "Rx\nTab Amlodipine 5 mg 1-0-0 x 30 days\nTab Metformin 500 mg 1-0-1", {}, force_local=True)
    assert rx["medicines"] and not rx["findings"]
    lab = ai.analyze("auto", None, "text/plain", "Haemoglobin 10.2 g/dL 12.0 - 15.5\nFasting glucose 131 mg/dL 70 - 100", {}, force_local=True)
    assert lab["findings"]
