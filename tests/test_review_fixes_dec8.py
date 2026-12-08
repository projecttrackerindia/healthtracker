"""8 Dec 2026 review fixes: guards so they do not quietly come back."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UH = (ROOT / "web" / "uh.html").read_text(encoding="utf-8")
BODY = (ROOT / "web" / "body.html").read_text(encoding="utf-8")
PARTNER = (ROOT / "partner" / "index.html").read_text(encoding="utf-8")
PDESK = (ROOT / "web" / "pdesk.js").read_text(encoding="utf-8")


def _scan_re():
    m = re.search(r"function recKind\(r\)\{return r\.doc==='prescription'\?'rx':r\.doc==='scan'\|\|/(.+?)/i\.test", UH)
    assert m, "recKind changed shape"
    return re.compile(m.group(1).replace("\\\\", "\\"), re.I)


def test_blood_tests_are_not_filed_as_scans():
    rx = _scan_re()
    for title in ("Kidney function", "Liver function test", "Direct bilirubin", "Thyroid function", "Sample collected"):
        assert not rx.search(title), title
    for title in ("CT scan abdomen", "USG whole abdomen", "Chest X-ray", "MRI brain", "Ultrasound pelvis", "2D Echo"):
        assert rx.search(title), title


def test_follow_up_card_names_the_next_action():
    assert "n:svcOn('visits')?'Book a doctor':'Show a doctor this report'" in UH
    assert "'Next: '+(nx.n||nx.t)" in UH


def test_quiet_places_stay_in_menu_and_rail():
    assert "function cfQuiet()" in UH
    assert "[...TABS(),...cfQuiet()]" in UH


def test_child_profile_size_is_not_birth_size():
    assert "bwB=bw&&bw<=6" in UH and "h.cur=bhB?" in UH


def test_hidden_organs_show_under_their_pins():
    assert "function sbReveal(W)" in BODY and "SBREV=pins.map" in BODY
    assert "if(SBON){const v=hipTop();if(v)return v}" in BODY


def test_partner_more_menu_and_doctor_today():
    assert 'id=\\"pmore\\"' in PARTNER or 'id="pmore"' in PARTNER
    assert "nav button.nx{display:none!important}" in PARTNER
    assert "if(ME&&BOOTV){BOOTV=false;" in PARTNER
    assert "ME.user.role === 'doctor'" in PDESK
