"""Report findings on the exact part (Dec 2026): the parts table, the rule-based reader, the cancer and urgency marks, and the
record flow. Run: python -m pytest -q tests/test_spots.py"""
import glob
import json
import os
import re
import struct
import uuid

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_spots.db"

import pytest  # noqa: E402

from api import spots as S  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORGANS = {"heart", "kidney", "liver", "lung", "pancreas", "thyroid", "breast", "stomach", "gut", "brain", "bladder", "spleen", "testis",
          "ovary", "bones", "prostate", "uterus"}
VIEWS = {"heart", "kidney", "liver", "lung", "pancreas", "thyroid", "breast", "stomach", "gut", "brain", "bladder", "spleen", "prostate", "uterus"}
JOINTS = {"skull", "spine", "shoulder", "elbow", "wrist", "hand", "hip", "knee", "ankle", "foot"}


# ---- the parts table -----------------------------------------------------------------------------------------------------------------
def test_parts_are_well_formed():
    assert len(S.PARTS) > 140
    for pid, p in S.PARTS.items():
        assert re.fullmatch(r"[a-z0-9_]+", pid)
        assert p["o"] in ORGANS, pid
        v = p["v"]
        assert v in VIEWS or (v.startswith("bones:") and v[6:] in JOINTS), (pid, v)
        assert p["n"] and p["s"] in (0, 1)
        if p["re"]:
            re.compile(p["re"].replace("{S}", "Left"))
        assert ("{S}" in p["re"]) == bool(p["s"]) or not p["re"] or pid in ("rul", "rml", "rll", "lul", "lll"), pid


def _names(path):
    b = open(path, "rb").read()
    n = struct.unpack("<I", b[12:16])[0]
    j = json.loads(b[20:20 + n])
    return [(x.get("name", ""), (x.get("extras") or {}).get("display_name", "")) for x in j.get("nodes", [])]


MODELS = {"heart": ["heart3-full", "heartf-full"], "lung": ["hd-lungs", "organ-lungs"], "kidney": ["hd-kidneys", "organ-kidneys", "organf-kidneys"],
          "bladder": ["hd-bladder", "organ-bladder"], "prostate": ["hd-male_reproductive", "organ-male_reproductive"], "liver": ["hd-liver", "organ-liver", "organf-liver"],
          "pancreas": ["hd-pancreas", "organ-pancreas", "organf-pancreas"], "spleen": ["hd-spleen", "organ-spleen"], "stomach": ["hd-stomach", "organ-stomach"],
          "gut": ["hd-intestines", "organ-intestines", "organf-intestines"], "brain": ["hd-brain", "organ-brain"], "uterus": ["organf-reproductive"], "breast": ["organf-breast"]}


def test_every_named_part_is_in_its_3d_model():
    """Each part's pattern finds a mesh in the model its view opens (joints are right-side models; the left is shown mirrored)."""
    for pid, p in S.PARTS.items():
        if not p["re"]:
            continue
        v = p["v"]
        files = [f"hd-{v[6:]}", f"organ-{v[6:]}", f"joint-{v[6:]}"] if v.startswith("bones:") else MODELS[v]
        paths = [g for f in files for g in glob.glob(f"{ROOT}/web/a/{f}.*.glb")]
        assert paths, (pid, files)
        rx = re.compile(p["re"].replace("{S}", "Right" if p["s"] else ""))
        found = [a or d for path in paths for a, d in _names(path) if (a and rx.search(a)) or (d and rx.search(d))]
        assert found, f"{pid}: no mesh matches {p['re']!r} in {files}"


def test_the_3d_page_loads_the_spots_script():
    body = open(f"{ROOT}/web/body.html", encoding="utf-8").read()
    assert body.index("/organs2.js") < body.index("/spots.js")
    assert "k==='spot'" in body


# ---- the rule-based reader -----------------------------------------------------------------------------------------------------------
CASES = [
    ("Undisplaced fracture of the distal end of left radius.", [("fracture", "radius", "left")]),
    ("Fracture neck of right femur.", [("fracture", "femur_neck", "right")]),
    ("Comminuted fracture of shaft of left tibia and fibula.", [("fracture", "tibia", "left"), ("fracture", "fibula", "left")]),
    ("Fracture of the left 5th and 6th ribs.", [("fracture", "rib", "left")]),
    ("Compression fracture of D12 vertebral body.", [("fracture", "t12", "")]),
    ("Diffuse disc bulge at L4-L5 indenting the thecal sac.", [("bulge", "disc_l4_l5", "")]),
    ("L5-S1 disc desiccation.", [("degeneration", "disc_l5_s1", "")]),
    ("LAD - 80% stenosis in proximal segment.", [("narrowing", "lad", "")]),
    ("RCA: 100% total occlusion mid segment.", [("narrowing", "rca", "")]),
    ("Stent in situ in proximal LAD, patent.", [("stent", "lad", "")]),
    ("Mild MR. Moderate TR.", [("leak", "mitral", ""), ("leak", "tricuspid", "")]),
    ("LVEF 35% with global hypokinesia.", [("weak", "lv", "")]),
    ("6 mm calculus in the right kidney lower pole.", [("stone", "kidney", "right")]),
    ("Calculus in right kidney and left ureter.", [("stone", "ureter", "left"), ("stone", "kidney", "right")]),
    ("Gall bladder calculus 12 mm.", [("stone", "gallbladder", "")]),
    ("Grade I fatty liver.", [("fatty", "liver", "")]),
    ("Acute thrombus in the left popliteal vein - DVT.", [("clot", "popliteal_vein", "left")]),
    ("A 2.1 cm nodule in the right upper lobe of the lung.", [("nodule", "rul", "")]),
    ("Consolidation in the right lower lobe - pneumonia.", [("infection", "rll", "")]),
    ("Bilateral pleural effusion.", [("fluid", "pleura", "left"), ("fluid", "pleura", "right")]),
    ("Acute infarct in the left MCA territory.", [("infarct", "mca", "left")]),
    ("Simple cyst in the left ovary measuring 3.2 cm.", [("cyst", "ovary", "left")]),
    ("Intramural fibroid in the uterus 2.4 cm.", [("fibroid", "uterus", "")]),
    ("Hypoechoic mass in the left breast at 2 o clock, BI-RADS 5.", [("mass", "breast", "left")]),
]


@pytest.mark.parametrize("text,want", CASES)
def test_reader_places_findings(text, want):
    got = [(s["kind"], s["part"], s["side"]) for s in S.parse(text)]
    assert got == want, (text, got)


@pytest.mark.parametrize("text", [
    "No fracture seen.", "No evidence of DVT in either lower limb.", "Normal study.", "No focal lesion in the liver.",
    "Kidneys are normal in size with no calculus or hydronephrosis.", "Mr. Kumar was referred by Dr. Rao.",
    "Single live intrauterine gestation of 20 weeks. Fetal growth appropriate.", "Placenta posterior, liquor adequate.",
    "Left axis deviation.", "Sinus rhythm, rate 78.", "",
])
def test_reader_leaves_normal_and_negated_lines_alone(text):
    assert S.parse(text) == []


def test_size_and_detail_are_kept():
    s = S.parse("6 mm calculus in the right kidney lower pole.")[0]
    assert s["size"] == "6 mm"
    s = S.parse("LAD - 80% stenosis in proximal segment.")[0]
    assert s["size"] == "80%" and s["detail"] == "proximal"
    s = S.parse("Fracture of the left 5th and 6th ribs.")[0]
    assert s["detail"] == "5th and 6th"


def test_spot_carries_where_it_opens():
    s = S.parse("Undisplaced fracture of the distal end of left radius.")[0]
    assert s["o"] == "bones" and s["v"] == "bones:wrist" and "radius" in s["n"]


def test_impression_section_is_found_in_a_whole_report():
    text = "CT ABDOMEN\nFindings: liver normal. Kidneys show...\nIMPRESSION: 8 mm calculus in the left ureter at the VUJ.\nDr. A Rao, Radiologist"
    assert [(s["kind"], s["part"], s["side"]) for s in S.from_text(text)] == [("stone", "ureter", "left")]


def test_no_more_than_eight():
    text = " ".join(f"Fracture of the {o} {b}." for o in ("left", "right") for b in ("radius", "ulna", "tibia", "fibula", "femur", "humerus"))
    assert len(S.parse(text)) == 8


# ---- cancer and urgency come from the report's words -------------------------------------------------------------------------------
@pytest.mark.parametrize("words,mark", [
    ("Histopathology: Invasive ductal carcinoma of the right breast, grade II.", "confirmed"),
    ("Spiculated nodule in the right upper lobe, suspicious for malignancy. Biopsy advised.", "suspected"),
    ("Hypoechoic mass in the left breast, BI-RADS 5.", "suspected"),
    ("Mass in the head of pancreas, ? neoplastic.", "suspected"),
    ("Fibroadenoma left breast, benign. No evidence of malignancy.", ""),
    ("Simple cyst in the left ovary.", ""),
    ("6 mm calculus in the right kidney.", ""),
])
def test_cancer_mark(words, mark):
    assert S.cancer_mark(words) == mark


def test_urgency():
    assert S.parse("Acute thrombus in the left popliteal vein.")[0]["urgent"] is True
    assert S.parse("RCA: 100% total occlusion.")[0]["urgent"] is True
    assert S.parse("LAD - 40% plaque, non significant.")[0]["urgent"] is False
    assert S.parse("Acute infarct in the left MCA territory.")[0]["urgent"] is True
    assert S.parse("L5-S1 disc desiccation.")[0]["urgent"] is False


# ---- the smart reader's spots are checked, never trusted -----------------------------------------------------------------------------
def test_clean_keeps_only_valid_spots_and_recomputes_marks():
    raw = [
        {"kind": "mass", "part": "rul", "side": "right", "words": "Spiculated nodule, suspicious for malignancy.", "ca": "confirmed", "urgent": False},
        {"kind": "fracture", "part": "not_a_part", "words": "x"},
        {"kind": "explode", "part": "lad", "words": "x"},
        {"kind": "stone", "part": "kidney", "side": "both", "words": "Bilateral renal calculi."},
        {"kind": "stone", "part": "kidney", "side": "left"},            # no words: dropped
        "not a dict",
    ]
    out = S.clean(raw)
    assert [(s["kind"], s["part"], s["side"]) for s in out] == [("mass", "rul", ""), ("stone", "kidney", "left"), ("stone", "kidney", "right")]
    assert out[0]["ca"] == "suspected"   # the reader said confirmed; the words say suspicious
    assert S.clean(None) == [] and S.clean("x") == []


def test_reading_uses_smart_spots_else_the_impression():
    smart = {"spots": [{"kind": "clot", "part": "popliteal_vein", "side": "right", "words": "Thrombus in right popliteal vein."}], "impression": "Fracture of left radius."}
    assert [s["part"] for s in S.for_reading(smart)] == ["popliteal_vein"]
    assert [s["part"] for s in S.for_reading({"spots": [], "impression": "Fracture of left radius."})] == ["radius"]
    assert S.for_reading({"impression": ""}, "") == []


def test_prompt_lists_every_part_and_kind():
    from api import ai
    for pid in S.PARTS:
        assert pid in ai.CLAUDE_SYSTEM
    for k in S.KINDS:
        assert k in ai.CLAUDE_SYSTEM


def test_local_reading_of_a_scan_report_has_spots():
    from api import ai
    text = "X-RAY LEFT WRIST AP/LAT\nIMPRESSION: Undisplaced fracture of the distal end of left radius.\nDr R Iyer"
    out = ai.analyze("report", None, "text/plain", text, {}, force_local=True)
    assert [(s["kind"], s["part"], s["side"]) for s in out["spots"]] == [("fracture", "radius", "left")]


# ---- records ---------------------------------------------------------------------------------------------------------------------------
def _family():
    from fastapi.testclient import TestClient
    import server
    from api.db import Base, engine
    Base.metadata.create_all(engine)
    c = TestClient(server.app)
    c.__enter__()
    c.headers.update({"x-tht": "1"})
    u = uuid.uuid4().hex[:8]
    r = c.post("/api/v1/auth/signup/start", json={"name": "Ravi K", "email": f"{u}@example.com", "phone": "9" + str(uuid.uuid4().int)[-9:].zfill(9), "password": "Zq!8vB#2mLp@9xT", "terms": True})
    r = c.post("/api/v1/auth/signup/verify", json={"flow": r.json()["flow"], "code": r.json()["demo"]})
    assert r.status_code == 200, r.text
    c.pid = c.post("/api/v2/people", json={"name": "Ravi K", "profile": {"sex": "male", "dob": "1970-02-01"}}).json()["id"]
    return c


def test_older_report_gets_spots_from_its_impression_and_sent_spots_are_cleaned():
    c = _family()
    r = c.post(f"/api/v2/people/{c.pid}/records", json={"kind": "report", "day": "2026-12-01", "data": {"title": "CT KUB", "impression": "6 mm calculus in the right kidney lower pole."}})
    assert r.status_code == 200, r.text
    r = c.post(f"/api/v2/people/{c.pid}/records", json={"kind": "report", "day": "2026-12-02", "data": {"title": "X-ray", "spots": [
        {"kind": "fracture", "part": "radius", "side": "left", "words": "Fracture of left radius.", "ca": "confirmed"}, {"kind": "bad", "part": "x", "words": "y"}]}})
    assert r.status_code == 200, r.text
    recs = {x["data"]["title"] if "data" in x else x["title"]: x for x in c.get(f"/api/v2/people/{c.pid}/records?kind=report").json()}
    kub = recs["CT KUB"]
    assert [(s["kind"], s["part"], s["side"]) for s in kub["spots"]] == [("stone", "kidney", "right")]
    xr = recs["X-ray"]
    assert [(s["kind"], s["part"], s["ca"]) for s in xr["spots"]] == [("fracture", "radius", "")]
