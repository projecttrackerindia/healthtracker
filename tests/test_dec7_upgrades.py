"""7 Dec 2026 upgrades that live in the page scripts: organ views framed in the room they have on a phone, tabs that fade
instead of cutting a word, and the one-time lock-screen question when reminders are first set up."""
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"
O2 = (WEB / "organs2.js").read_text(encoding="utf-8")
BODY = (WEB / "body.html").read_text(encoding="utf-8")
UH = (WEB / "uh.html").read_text(encoding="utf-8")


def test_every_organ_is_framed_above_the_names_strip_and_sheet():
    assert "function o2PhoneFit(snap)" in O2 and "function o2FitBox(b,snap)" in O2
    # the resting sheet height, the caption and the names strip are all kept clear
    assert "H-8-cd.offsetHeight" in O2 and "$('#o2cap')" in O2 and "(O2.cs==='num'?52:0)" in O2
    # it wraps the organ view last, so it sees the final controls and sheet; it follows later size changes smoothly
    assert O2.rstrip().count("vOrgan=async function(o){if(o2CtKey(o))o2Cells();await _vOrganF(o);") == 1
    assert "new ResizeObserver" in O2 and "o2PhoneFit(false)" in O2
    # tours move their own camera and are left alone
    assert "O2FITSKIP=new Set(['urine','bloodtour','nerves','lymph'])" in O2


def test_whole_body_nerves_show_the_whole_body():
    assert "const _o2NervModeF=o2NervMode;" in O2 and "setFromObject(LAY[5])" in O2


def test_cells_button_is_in_the_sheet_before_framing_when_it_can_be():
    assert "if(O2CTD)add(O2CTD);else o2Cells().then(add)" in O2
    assert ".then(d=>(O2CTD=d))" in O2


def test_tabs_fade_instead_of_cutting_a_word():
    assert "function o2Fades()" in O2 and "#o2bar .o2seg.fr" in O2 and "#o2bar .o2chips.fr" in O2


def test_short_phones_give_the_heart_more_room():
    assert "@media (max-height:760px) and (max-width:699px){body.h3 #ttl{display:none}}" in O2


def test_new_organ_script_is_loaded():
    assert "/organs2.js?v=14" in BODY and "/organs2.js?v=13" not in BODY


def test_lock_screen_question_comes_with_reminder_setup():
    assert "async function lockAsk()" in UH and "Show medicine names on your lock screen?" in UH
    # asked after the phone subscribes and before the test notification, so the test already follows the answer
    assert "await API('/api/v1/push/subscribe',{json:{subscription:sub.toJSON()}});await lockAsk();await API('/api/v1/push/test'" in UH
    # a medicine added when notifications are already on asks once too
    assert "Notification.permission==='granted')setTimeout(lockAsk,400)" in UH
    # the answer is the existing setting, asked only while not chosen
    assert "if(L.chosen)return seen()" in UH and "API('/api/v2/notify-prefs/lock',{method:'PUT',json:{details:v}})" in UH
