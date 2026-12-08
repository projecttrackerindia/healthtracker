"""8 Dec 2026 3D body audit fixes: every lab result has a place on every body, the women's screens show real models, and the
3D screens use the same "outside lab range" wording as the app. Guards so they do not quietly come back."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
BODY = (WEB / "body.html").read_text(encoding="utf-8")
O2 = (WEB / "organs2.js").read_text(encoding="utf-8")


def _part_center():
    i = BODY.index("function partCenter(o){")
    return BODY[i:BODY.index("\n return null}", i)]


def test_lymph_nerves_and_child_parts_have_a_place():
    pc = _part_center()
    assert "if(o==='lymph')" in pc, "lymph-node results need a pin (the neck nodes)"
    assert "nerves:{pin:/^left median nerve$/i}" in BODY, "nerve tests pin on the arm nerve"
    assert "/^(brain|pituitary|eye|ear|teeth|skin|bones|nerves)$/" in pc, "children's head and limb parts come from their own skin"
    assert "o==='stomach'" in pc and "o==='oesophagus'" in pc, "girls' bodies have no stomach or food pipe in the organ set"


def test_child_pins_follow_the_childs_proportions():
    pc = _part_center()
    assert "return kidPt(c)" in pc, "atlas points on a child must go through the same bend as the child's organs"
    assert "KIDW={y0:ab.min.y,H:Ha,cx,cz,lm,ref}" in BODY, "kidApply records the bend it applied"


def test_women_screens_use_real_models():
    m = re.search(r"OGF_F\.breast='/a/(organf-breast\.[0-9a-f]{8}\.glb)'", BODY)
    assert m and (WEB / "a" / m.group(1)).exists(), "the breast close-up model must exist"
    assert "OGF_F.ovary=OGF_F.uterus;" in BODY, "the ovaries open on the reproductive model, not a camera in the pelvis"
    assert "const oo=o==='ovary'?'uterus':o" in BODY, "and sit where the uterus sits"
    lar = re.search(r"/a/(sb-larynx\.[0-9a-f]{8}\.glb)", BODY)
    assert lar and (WEB / "a" / lar.group(1)).exists(), "the men's voice box model must exist"


def test_bone_results_open_on_the_spine_not_a_knee():
    assert ":/ankle|foot|heel|toe|calcan/i.test(t)?'foot':'spine'}" in O2


def test_brain_labels_name_parts_seen_from_the_front():
    i = BODY.index(" brain:[[")
    row = BODY[i:BODY.index("]],", i)]
    assert "Temporal lobe" in row and "Occipital lobe" not in row


def test_3d_screens_say_outside_lab_range():
    for s in ("' the lab marked'", "more the lab marked", "fl+' the lab marked'", "'The lab marked this value."):
        assert s not in BODY, s
    assert "(nb>1?' values':' value')+' outside lab range'" in BODY


def test_every_condition_model_exists_and_is_credited():
    m = re.search(r"const O2CF=/\*CF\*/(\{.*?\})/\*CF\*/", O2, re.S)
    assert m, "condition model map"
    files = re.findall(r"'/a/([^']+\.glb)'", m.group(1))
    assert len(files) >= 14
    for f in files:
        assert (WEB / "a" / f).exists(), f
    for who in ("e.siawosh", "Visible Heart Laboratories", "neorenal", "Ritasodontology", "University of Dundee"):
        assert who in BODY, who


def test_conditions_for_doctors_and_own_results_only():
    assert "Object.prototype.hasOwnProperty.call(DATA,'specialty')" in O2, "doctors are recognised by the visit screen's specialty"
    assert "fRank(f)>=2" in O2, "families see a condition only from their own flagged results"


def test_children_under_7_see_milk_teeth():
    m = re.search(r"return '/a/(teeth-milk\.[0-9a-f]{8}\.glb)'", O2)
    assert m and (WEB / "a" / m.group(1)).exists()
    assert "DATA.person.age<7" in O2


def test_early_pregnancy_weeks_use_embryo_shapes():
    baby = (WEB / "baby.html").read_text(encoding="utf-8")
    for w in ("06", "07", "08", "09", "10"):
        m = re.search(rf"(pb-w{w}e\.[0-9a-f]{{8}}\.glb)", baby)
        assert m and (WEB / "a" / m.group(1)).exists(), w
    assert "Carnegie" in baby
