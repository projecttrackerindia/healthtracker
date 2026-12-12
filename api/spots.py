"""Where a report says something is (Dec 2026).

A scan, ECG, echo, angiogram or biopsy report names a place: "fracture of the left distal radius", "70% stenosis of proximal LAD",
"6 mm calculus in the right kidney". Each such finding becomes a spot the 3D body can show on that exact part:

    {"kind": "fracture", "part": "radius", "side": "left", "detail": "distal", "size": "", "words": "<the report's sentence>",
     "ca": "", "urgent": False, "o": "bones", "v": "bones:wrist", "n": "Forearm bone on the thumb side (radius)"}

The list of parts lives in web/spots.js (SPOT_PARTS), which the 3D side uses to find each part in the model files; this module
reads it from there so the two can never disagree. The smart reader (Claude) returns spots in its JSON; `clean` keeps only valid
ones and recomputes the cancer and urgency marks from the report's own words, so the app never says more than the report does.
`parse` is the rule-based reader used when there is no smart reading (and for reports saved before spots existed): it only acts
on a sentence that names both a finding and a place, and skips negated sentences ("no fracture", "no evidence of DVT").
"""
from __future__ import annotations

import json
import os
import re

_JS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "spots.js")
PARTS: dict = json.loads(open(_JS, encoding="utf-8").read().split("/*PARTS*/")[1])
KINDS = ("fracture", "dislocation", "clot", "stone", "infarct", "mass", "fibroid", "nodule", "cyst", "narrowing", "aneurysm", "bleed", "infection",
         "inflammation", "fluid", "tear", "degeneration", "bulge", "enlargement", "stent", "fatty", "weak", "leak", "scar", "other")
MAX = 8

# ---- cancer and urgency come from the report's words, never from a guess ----------------------------------------------------------
CANCER = re.compile(r"carcinoma|malignan|metasta|lymphoma|sarcoma|cancer|neoplas|leukaemia|leukemia|myeloma|\bca\b\.?\s+(of\s+)?[a-z]|blastoma|seminoma|melanoma", re.I)
HEDGE = re.compile(r"suspicious|suspect|suggestive|likely|probabl|possib|query|\?|cannot be ruled|can ?not be excluded|rule out|to rule|r/o|"
                   r"differential|\bvs\.?\b|versus|consider|concern|bi-?rads\s*[45]|lung-?rads\s*4|ti-?rads\s*[45]|pi-?rads\s*[45]|li-?rads\s*[45]|indeterminate|further evaluation|biopsy (is )?(advised|recommended|suggested)", re.I)
SUSPECT = re.compile(r"bi-?rads\s*(category\s*)?[45]|lung-?rads\s*4|ti-?rads\s*[45]|pi-?rads\s*[45]|li-?rads\s*[45]|suspicious|neoplastic", re.I)
NOT_CANCER = re.compile(r"\b(benign|no (evidence of )?malignan|negative for malignan|no (atypical|malignant) cells)", re.I)
URGENT = re.compile(r"\bacute\b|critical|total(ly)? occlu|100\s*%|\b9\d\s*%|rupture|large|massive|severe|significant (stenosis|narrowing)|"
                    r"emergen|urgent|immediate|saddle|tension|mid-?line shift|herniation of (the )?brain", re.I)


def cancer_mark(words: str) -> str:
    """'confirmed' only when the report names a cancer without doubt; 'suspected' when it raises one; '' otherwise."""
    w = words or ""
    if NOT_CANCER.search(w) and not re.search(r"malignan(t|cy) (cells|tumou?r) (seen|present|identified)", w, re.I):
        return ""
    if CANCER.search(w):
        return "suspected" if HEDGE.search(w) else "confirmed"
    return "suspected" if SUSPECT.search(w) else ""


def urgent_mark(kind: str, words: str) -> bool:
    if kind in ("clot", "bleed") or (kind == "infarct" and re.search(r"\bacute|\bstemi|evolving|hyperacute|fresh", words or "", re.I)):
        return True
    if kind == "aneurysm" and re.search(r"(\d+(\.\d+)?)\s*cm", words or "") and float(re.search(r"(\d+(\.\d+)?)\s*cm", words).group(1)) >= 5:
        return True
    return bool(URGENT.search(words or "")) and kind in ("narrowing", "fracture", "dislocation", "aneurysm", "infection", "fluid", "weak", "mass", "other")


def _decorate(s: dict) -> dict:
    p = PARTS[s["part"]]
    s.update({"o": p["o"], "v": p["v"], "n": p["n"]})
    return s


def clean(raw, text: str = "") -> list[dict]:
    """Keep only well-formed spots; cancer and urgency are worked out again from the words."""
    out, seen = [], set()
    for x in raw if isinstance(raw, list) else []:
        if not isinstance(x, dict):
            continue
        kind, part = str(x.get("kind") or "").strip().lower(), str(x.get("part") or "").strip().lower()
        words = re.sub(r"\s+", " ", str(x.get("words") or "")).strip()[:200]
        if kind not in KINDS or part not in PARTS or not words:
            continue
        side = str(x.get("side") or "").strip().lower()
        side = side if side in ("left", "right", "both") and PARTS[part]["s"] else ""
        sides = ["left", "right"] if side == "both" else [side]
        for sd in sides:
            key = (kind, part, sd)
            if key in seen:
                continue
            seen.add(key)
            out.append(_decorate({"kind": kind, "part": part, "side": sd, "detail": str(x.get("detail") or "").strip()[:60],
                                  "size": str(x.get("size") or "").strip()[:30], "words": words,
                                  "ca": cancer_mark(words), "urgent": urgent_mark(kind, words)}))
    return out[:MAX]


# ---- the rule-based reader ----------------------------------------------------------------------------------------------------------
KIND_RX = [  # order matters: the first kind found in a sentence wins
    ("stent", r"\bstent(ed|s)?\b|\bptca\b|angioplast|\bdes\b in situ"),
    ("fracture", r"fractur|#\s*(of\s+)?(the\s+)?(left|right|lt|rt|shaft|neck|distal|proximal)|\bbroken\b|crack in"),
    ("dislocation", r"dislocat|subluxat"),
    ("clot", r"thromb|\bclot\b|\bdvt\b|embol(us|ism|i\b)|\bpe\b(?!rcent)"),
    ("infarct", r"(?<!old )\binfarct|\bischaemi|\bischemi|\bstemi\b|\bnstemi\b|\bmi\b(?=\s*\()|myocardial infarction|lacunar"),
    ("aneurysm", r"aneurysm|ectasia"),
    ("bleed", r"haemorrhag|hemorrhag|\bbleed|haematoma|hematoma"),
    ("stone", r"calcul|\bstones?\b|lith(iasis)?\b|nephrolith|cholelith|urolith"),
    ("narrowing", r"stenos|narrow|block(age|ed)?\b|occlu|\blesion\b.*%|\d{2,3}\s*%\s*(lesion|disease)|plaque|\btvd\b|\bdvd\b|\bsvd\b|triple vessel|double vessel|single vessel"),
    ("tear", r"\btear\b|\btorn\b|rupture of (the )?(acl|pcl|ligament|tendon|menisc|rotator|cuff)"),
    ("bulge", r"bulg|protru|extru|herniat|\bpivd\b|prolaps(e|ed) disc"),
    ("leak", r"regurgita|incompeten|\b(trivial|trace|mild|moderate|severe|grade\s*[1-4i]+)\s+(mr|tr|ar|pr)\b"),
    ("weak", r"\bef\b\s*(of\s*)?(is\s*)?[1-4]\d\s*%|ejection fraction\s*(of\s*)?(is\s*)?[1-4]\d\s*%|hypokines|akines|dyskines|lv dysfunction|systolic dysfunction|cardiomyopathy"),
    ("fibroid", r"fibroid|leiomyom|\bmyoma|adenomyo"),
    ("cyst", r"\bcyst|cystic"),
    ("nodule", r"nodul|\bpolyp"),
    ("mass", r"\bmass\b|tumou?r|\b(a|the)\s+growth\b|growth (in|at|over|involving)\b|space occupying|\bsol\b|neoplas|carcinoma|malignan|metasta|lump|lymphoma|sarcoma"),
    ("infection", r"pneumoni|consolidat|tubercul|\bkoch|abscess|infect|osteomyelit|pyelonephrit|appendicit"),
    ("inflammation", r"inflamm|\w+itis\b|oedema|edema|thicken"),
    ("fluid", r"effusion|ascites|collection|hydronephros|hydroureter|fluid"),
    ("fatty", r"fatty|steatos"),
    ("enlargement", r"enlarg|megaly|hypertroph|dilat|distend|\bbph\b"),
    ("degeneration", r"degenerat|spondylo(sis|tic)|osteophyt|arthrit|arthros|desiccat|osteopor|osteopen"),
    ("scar", r"scar|fibros|fibrotic|calcified granuloma|old infarct"),
    ("other", r"\blesion|opacit|hypodens|hyperdens|hypoecho|hyperecho|hyperintens|hypointens|\bfoc(us|al|i)\b|\bspot\b"),
]
KIND_RX = [(k, re.compile(r, re.I)) for k, r in KIND_RX]
NEG = re.compile(r"\b(no|not|nil|without|negative for|free of|absence of|absent|rule[sd]? out|r/o|resolved|normal)\b", re.I)
NORMAL_LINE = re.compile(r"^\s*(no (significant |obvious |acute )?abnormalit|normal (study|scan|ecg|echo|x-?ray)|study is within normal|within normal limits\.?$|unremarkable)", re.I)

ORD = {"1": "first", "2": "second", "3": "third", "4": "fourth", "5": "fifth", "6": "sixth", "7": "seventh", "8": "eighth", "9": "ninth", "10": "tenth", "11": "eleventh", "12": "twelfth"}

# place words -> part (first match wins, so the specific ones come first)
PLACE_RX = [
    (r"\b(left main|lmca|\blm\b)", "lm"), (r"\blad\b|left anterior descending", "lad"), (r"\bd1\b|\bd2\b|diagonal", "diagonal"),
    (r"\bom\d?\b|obtuse marginal", "om"), (r"\blcx\b|\blcx\b|circumflex", "lcx"), (r"\bpda\b|posterior descending", "pda"), (r"\brca\b|right coronary", "rca"),
    (r"mitral|\b(trivial|trace|mild|moderate|severe)\s+m[rs]\b", "mitral"), (r"aortic valve|aortic (stenosis|regurgitation|sclerosis)|\b(mild|moderate|severe)\s+a[sr]\b", "aortic_valve"), (r"tricuspid|\b(trivial|trace|mild|moderate|severe)\s+tr\b", "tricuspid"), (r"pulmonary valve|pulmon(ic|ary) stenosis", "pulmonary_valve"),
    (r"\blv\b|left ventric|ejection fraction|\blv ?ef\b|\bef\b|lvh|\bwall motion|hypokines|akines", "lv"), (r"\brv\b|right ventric", "rv"), (r"\bla\b|left atri", "la"), (r"\bra\b|right atri", "ra"),
    (r"\bivs\b|interventricular septum|septal", "septum"), (r"\btvd\b|\bdvd\b|\bsvd\b|triple vessel|double vessel|single vessel|coronary arter", "heart"), (r"abdominal aort|infrarenal aort|\baaa\b", "abdominal_aorta"), (r"aort(a|ic root|ic arch)", "aorta"),
    (r"right upper lobe|\brul\b", "rul"), (r"right middle lobe|\brml\b", "rml"), (r"right lower lobe|\brll\b", "rll"), (r"lingula", "lingula"),
    (r"left upper lobe|\blul\b", "lul"), (r"left lower lobe|\blll\b", "lll"), (r"trache", "trachea"), (r"bronch(us|i)\b", "bronchus"),
    (r"pleura|pleural", "pleura"), (r"pulmonary arter|pulmonary embol|\bpe\b", "pulmonary_artery"), (r"\blungs?\b|pulmonary|hemithorax|lung field", "lung"),
    (r"ureter|\bpuj\b|\bvuj\b|vesico.?ureteric|pelvi.?ureteric", "ureter"), (r"adrenal|suprarenal", "adrenal"), (r"renal arter", "renal_artery"), (r"renal vein", "renal_vein"),
    (r"kidney|renal|\bpcs\b|pelvicalyceal|calyx|calyc", "kidney"), (r"(?<!gall )(?<!gall)\bbladder|vesical", "bladder"), (r"prostat|\bbph\b", "prostate"), (r"testi(s|cle|cular)|scrot", "testis"),
    (r"gall ?bladder|cholelith|cholecyst", "gallbladder"), (r"\bcbd\b|bile duct|biliary", "cbd"), (r"portal vein", "portal_vein"),
    (r"right lobe of (the )?liver|segment (v|vi|vii|viii|[5-8])\b", "liver_right"), (r"left lobe of (the )?liver|segment (ii|iii|iv|[2-4])\b", "liver_left"), (r"liver|hepat", "liver"),
    (r"head of (the )?pancrea|pancreatic head|uncinate", "pancreas_head"), (r"tail of (the )?pancrea|pancreatic tail", "pancreas_tail"),
    (r"body of (the )?pancrea|pancreatic body", "pancreas_body"), (r"pancreatic duct|\bmpd\b", "pancreatic_duct"), (r"pancrea", "pancreas"),
    (r"spleen|splen", "spleen"), (r"oesophag|esophag", "oesophagus"), (r"duoden", "duodenum"), (r"stomach|gastric|antrum|pylor", "stomach"),
    (r"appendi", "appendix"), (r"caecum|cecum|ileocaecal|ileocecal", "caecum"), (r"ascending colon|hepatic flexure", "colon_ascending"),
    (r"transverse colon", "colon_transverse"), (r"sigmoid", "sigmoid"), (r"descending colon|splenic flexure", "colon_descending"), (r"rect(um|al)\b|anorect", "rectum"),
    (r"jejun|ile(um|al)\b|small bowel|small intestin", "small_bowel"),
    (r"\bmca\b|middle cerebral", "mca"), (r"\baca\b|anterior cerebral", "aca"), (r"\bpca\b|posterior cerebral", "pca"), (r"\bica\b|internal carotid", "ica"),
    (r"basilar", "basilar"), (r"frontal", "frontal"), (r"parietal", "parietal"), (r"temporal|hippocamp", "temporal"), (r"occipital", "occipital"),
    (r"cerebell", "cerebellum"), (r"\bpons\b|medulla|brain ?stem|midbrain", "brainstem"), (r"basal ganglia|thalam|putamen|caudate nucleus|internal capsule|lentiform", "basal_ganglia"),
    (r"\bbrain\b|cerebr|intracranial|periventricular", "brain"),
    (r"cervix|cervical (canal|os|lesion|growth)", "cervix"), (r"fallopian|hydrosalpin|tub(al|e) ", "fallopian"), (r"ovar|adnex", "ovary"),
    (r"endometri|uter|myometri|fibroid|leiomyom", "uterus"), (r"breast|mammo|bi-?rads|axill", "breast"), (r"thyroid", "thyroid"),
    (r"skull|cranial vault|calvari", "skull"),
    (r"\bribs?\b|costal", "rib"), (r"clavic", "clavicle"), (r"scapul|glenoid", "scapula"),
    (r"rotator cuff|supraspinatus|infraspinatus|subscapularis|shoulder joint|acromio", "shoulder_joint"),
    (r"supracondylar|(distal|lower end of (the )?) humer|condyle of (the )?humer|epicondyl", "humerus_distal"),
    (r"humer", "humerus"), (r"olecranon", "olecranon"), (r"radial head|head of (the )?radius|neck of (the )?radius", "radius_head"),
    (r"scaphoid", "scaphoid"), (r"colles|smith'?s fracture|distal radius|radius|radial", "radius"), (r"ulna", "ulna"),
    (r"capitate|hamate|lunate|pisiform|trapezi|triquetr|carpal", "carpal"), (r"metacarp|boxer", "metacarpal"), (r"phalan\w* of (the )?(finger|thumb)|finger|thumb", "finger"),
    (r"neck of (the )?femur|femoral neck|intertrochanter|trochanter|head of (the )?femur|femoral head|\bavn\b|hip joint|acetabul", "femur_neck"),
    (r"pelvi(s|c bone)|ilium|iliac (bone|wing|crest)|pubic ram|ischi", "pelvis"),
    (r"patell", "patella"), (r"\bacl\b|\bpcl\b|cruciate|menisc|collateral ligament of (the )?knee|knee joint", "knee_joint"),
    (r"malleol|ankle|pilon|bimalleolar|trimalleolar", "ankle"), (r"talus|talar", "talus"), (r"calcane|heel", "calcaneus"),
    (r"metatars", "metatarsal"), (r"\btoes?\b|hallux", "toe"), (r"tibia|tibial plateau", "tibia"), (r"fibula", "fibula"), (r"femur|femoral shaft|femoral", "femur"),
    (r"popliteal vein", "popliteal_vein"), (r"(anterior |posterior )?tibial vein|peroneal vein|calf vein", "tibial_vein"), (r"femoral vein|\bcfv\b|\bsfv\b", "femoral_vein"),
    (r"saphenous|\bgsv\b|\bssv\b|varicos", "saphenous_vein"), (r"popliteal arter", "popliteal_artery"), (r"femoral arter|\bsfa\b|\bcfa\b", "femoral_artery"),
    (r"\bsacr(um|al)\b|coccy", "sacrum"),
]
# "neck of the right femur": the side may sit between "of the" and the part
PLACE_RX = [(re.compile(r.replace("of (the )?", r"of (the )?(?:(?:left|right|lt|rt)\.? )?"), re.I), p) for r, p in PLACE_RX]
GENERIC = {"lung", "liver", "pancreas", "brain", "heart"}
VESSEL_FIRST = {"popliteal_vein", "tibial_vein", "femoral_vein", "saphenous_vein", "popliteal_artery", "femoral_artery"}
LEVEL = re.compile(r"\b([CTLD])\s*[- ]?(\d{1,2})\s*(?:[-–/]|and|to)\s*([CTLDS])?\s*[- ]?(\d{1,2})\b", re.I)
SPINE_CTX = re.compile(r"disc|pivd|interverteb|spin|vertebr|canal|foramin|thecal|nerve root|cord|listhesis|level", re.I)
PREG = re.compile(r"f(o)?et(al|us)|gestation|intra-?uterine (pregnancy|gestation)|\bliquor\b|placent|\bcrl\b|\bbpd\b|amniotic|\bga\b|weeks? \d+ days?", re.I)
ONE_LEVEL = re.compile(r"\b([CTLD])\s*[- ]?(\d{1,2})\b(?!\s*(?:[-–/]|and|to)\s*[CTLDS]?\s*\d)(?!\s*%)", re.I)
SIZE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:x\s*\d+(?:\.\d+)?\s*)*(mm|cm)\b", re.I)
PCT = re.compile(r"(\d{2,3})\s*(?:-\s*\d{2,3}\s*)?%")


def _disc(a: str, n1: int, b: str, n2: int) -> str:
    a, b = a.lower().replace("d", "t"), (b or a).lower().replace("d", "t")
    key = f"disc_{a}{n1}_{b}{n2}"
    if key in PARTS:
        return key
    if a == "t" and b in ("t", "l"):
        return "disc_t"
    return ""


def _sides(sent: str, at: int = -1) -> list[str]:
    """The side of the place named at `at`: 'bilateral' means both; otherwise the side word nearest before it (or just after)."""
    s = sent.lower()
    if re.search(r"\bbilateral|\bboth (sides|kidneys|lungs|legs|knees|hips|breasts|ovaries)\b|\bbil\.?\b", s):
        return ["left", "right"]
    words = [(m.start(), "left" if m.group(1)[0] == "l" else "right") for m in re.finditer(r"\b(left|lt\.?|right|rt\.?)\b", s)]
    if not words:
        return [""]
    if at >= 0:
        before = [w for w in words if w[0] <= at]
        if before:
            return [before[-1][1]]
        after = [w for w in words if 0 <= w[0] - at <= 40]
        if after:
            return [after[0][1]]
    return [words[0][1]] if len({w[1] for w in words}) == 1 else ["left", "right"]


def _negated(sent: str, at: int) -> bool:
    before = sent[:at]
    m = list(NEG.finditer(before))
    if not m:
        return False
    tail = before[m[-1].end():]
    return not re.search(r"\b(but|however|except|although|with)\b|[;:]", tail, re.I)


def _place(sent: str, kind: str) -> list[tuple[str, str, int]]:
    """[(part, detail, where the place is named)] for one sentence, at most three places."""
    lv = LEVEL.search(sent)
    if lv and SPINE_CTX.search(sent) and kind not in ("fracture",):
        p = _disc(lv.group(1), int(lv.group(2)), lv.group(3) or "", int(lv.group(4)))
        if p:
            return [(p, f"{lv.group(1).upper().replace('D', 'T')}{lv.group(2)}-{(lv.group(3) or lv.group(1)).upper().replace('D', 'T')}{lv.group(4)}", lv.start())]
    one = ONE_LEVEL.search(sent)
    if one and re.search(r"vertebra|compression|collapse|wedg|spine|spinal|listhesis", sent, re.I):
        p = f"{one.group(1).lower().replace('d', 't')}{int(one.group(2))}"
        if p in PARTS:
            return [(p, "", one.start())]
    hits = []
    for rx, part in PLACE_RX:
        m = rx.search(sent)
        if m and not any(m.start() < h.end() and h.start() < m.end() for _, h in hits):   # one place word, one part
            hits.append((part, m))
    if not hits:
        return []
    if kind == "clot":   # "thrombus in the popliteal vein" names the vein, not the knee
        vs = [(p, m) for p, m in hits if p in VESSEL_FIRST or p in ("pulmonary_artery", "portal_vein", "renal_vein")]
        if vs:
            return [(vs[0][0], "", vs[0][1].start())]
    organs = {PARTS[p]["o"] for p, _ in hits if p not in GENERIC}
    hits = [(p, m) for p, m in hits if not (p in GENERIC and PARTS[p]["o"] in organs)][:3]   # "nodule in the right upper lobe of the lung": the lobe
    d = re.search(r"\b(proximal|mid(dle)?|distal|upper|lower|shaft|neck|head|base|tip|lateral|medial|anterior|posterior|ostial|apical)\b", sent, re.I)
    out = []
    for part, m in hits:
        detail = d.group(1).lower() if d and PARTS[part]["o"] in ("bones", "heart") else ""
        if part in ("rib", "metacarpal", "metatarsal", "finger", "toe"):
            n = re.search(r"\b\d{1,2}(?:st|nd|rd|th)?(?:\s*(?:,|and|&|to|-)\s*\d{1,2}(?:st|nd|rd|th)?)*(?=\s*(?:ribs?|metacarp|metatars|finger|toe|digit))", sent, re.I)
            detail = n.group(0) if n else detail
        if part == "radius" and re.search(r"head|neck", sent, re.I):
            part = "radius_head"
        out.append((part, detail, m.start()))
    return out


def _sentences(text: str) -> list[str]:
    t = re.sub(r"\r", "\n", text or "")
    t = re.sub(r"(?m)^\s*(?:\d+[.)]|[-•*])\s+", "\n", t)
    parts = re.split(r"(?<=[.;])\s+(?=[A-Z0-9#])|\n+", t)
    return [p.strip(" .;-") for p in parts if len(p.strip()) > 6]


def parse(text: str) -> list[dict]:
    """Spots from an IMPRESSION / CONCLUSION (or a whole short scan report)."""
    raw = []
    for sent in _sentences(text)[:40]:
        if NORMAL_LINE.search(sent) or PREG.search(sent):   # a pregnancy scan is about the baby; it has its own view
            continue
        kind, at = "", -1
        for k, rx in KIND_RX:
            m = rx.search(sent)
            if m and not _negated(sent, m.start()):
                kind, at = k, m.start()
                break
        if not kind:
            continue
        sz = SIZE.search(sent)
        pct = PCT.search(sent) if kind == "narrowing" else None
        size = f"{pct.group(1)}%" if pct else (f"{sz.group(1)} {sz.group(2).lower()}" if sz else "")
        for part, detail, at_place in _place(sent, kind):
            if kind == "fatty" and part not in ("liver", "liver_right", "liver_left", "pancreas"):
                continue
            if kind == "weak" and PARTS[part]["o"] != "heart":
                continue
            if kind == "leak" and part not in ("mitral", "aortic_valve", "tricuspid", "pulmonary_valve"):
                continue
            if kind == "fibroid" and part != "uterus":
                continue
            for sd in _sides(sent, at_place) if PARTS[part]["s"] else [""]:
                raw.append({"kind": kind, "part": part, "side": sd, "detail": detail, "size": size, "words": sent})
    return clean(raw)


SECTION = re.compile(r"(?is)\b(impression|conclusion|opinion|final diagnosis|diagnosis|summary of findings)\s*[:\-]\s*(.+?)(?=\n\s*(?:advice|recommendation|note|dr\.?|consultant|radiologist|signature|end of report)\b|\Z)")


def from_text(text: str) -> list[dict]:
    """A whole report's text: read its IMPRESSION / CONCLUSION section when it has one."""
    m = SECTION.search(text or "")
    return parse(m.group(2)[:2000] if m else "")


def for_reading(out: dict, text: str = "") -> list[dict]:
    """The spots to keep with a reading: the smart reader's when it gave any, else the rules on the printed impression."""
    sp = clean(out.get("spots"), text) if out.get("spots") else []
    if sp:
        return sp
    imp = str(out.get("impression") or "").strip()
    return parse(imp) if imp else from_text(text)
