"""Food & Move: diet mode per person, meals logged by tap, voice text or photo, a regional dish library with a dish
score and a personal "fit", plans and ideas from the lab's own marks, a family kitchen, and minutes moved.

Rules this module keeps (plan doc "Daily Food & Fitness", sections Safety rules and Food plans from your reports):
* General wellness only. A lab mark adds a food focus and a doctor line; never a treatment diet. A person on diabetes,
  lipid or BP medicine, or anyone pregnant with a sugar mark, is routed to the doctor or a registered dietitian.
* Only values the lab itself marked high or low are read (the same rule as the Lab tab).
* Pregnancy: plate parts, no calorie target, no fasting plan. Children: plate parts, no calorie numbers.
  BMI under 18.5: no weight-loss mode. A target is never below the person's resting energy.
* Meals are health records (encrypted, per profile, export and delete as every record). A photo is read and dropped:
  nothing of it is stored.
"""
from __future__ import annotations

import base64
import datetime as _dt
import json
import math
import re
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import csrf, limit, need_user
from .db import get_db
from .family import decrypt, encrypt
from .models import HealthRecord, Person, User
from .people import active_pregnancy, age, person_or_404, profile, ai_consent, AI_OFF, AI_ASK

r = APIRouter(prefix="/api/v2/food", dependencies=[Depends(csrf)])
DATA = Path(__file__).resolve().parent / "data" / "dishes_tn.json"
SLOTS = ("breakfast", "lunch", "snack", "dinner")
STYLES = ("veg", "egg", "nonveg", "vegan", "jain")
ACTIVITY = {"sit": 1.2, "feet": 1.375, "physical": 1.55, "exercise": 1.55}
MODES = {"eat": "Eat better", "lose": "Lose weight", "gain": "Gain muscle", "gainw": "Gain weight", "strength": "Strength",
         "preg": "Pregnancy plate", "mother": "Mother's plate", "growth": "Growth plate"}
GROUPS = ("grain", "protein", "veg", "fruit", "dairy")
GROUP_NAME = {"grain": "Grains & millets", "protein": "Dal, egg, fish or meat", "veg": "Vegetables", "fruit": "Fruit", "dairy": "Milk & curd"}


# ---- dish library -------------------------------------------------------------------------------------------------------
@lru_cache(maxsize=1)
def library() -> dict:
    j = json.loads(DATA.read_text(encoding="utf-8"))
    j["by_id"] = {d["id"]: d for d in j["dishes"]}
    return j


def dish(did: str) -> dict | None:
    return library()["by_id"].get(did)


def dish_score(d: dict) -> str:
    """Same for everyone: protein, fibre and whole grains up; fried, sweet and salty down."""
    t, s = set(d["tags"]), 0
    s += 2 if d["protein"] >= 12 else 1 if d["protein"] >= 7 else 0
    s += 2 if d["fibre"] >= 5 else 1 if d["fibre"] >= 3 else 0
    s += 1 if t & {"millet", "wholegrain", "dal", "greens", "fruit"} else 0
    s -= 2 if "fried" in t else 0
    s -= 2 if "sweet" in t else 0
    s -= 1 if "salty" in t else 0
    s -= 1 if ("coconut" in t and d["fat"] >= 10) else 0
    return "Super" if s >= 5 else "High" if s >= 3 else "Medium" if s >= 0 else "Low"


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9஀-௿ ]+", " ", (s or "").lower()).strip()


@lru_cache(maxsize=1)
def _alias_index() -> list[tuple[str, str]]:
    out = []
    for d in library()["dishes"]:
        for a in [d["name"], d["ta"], *d["aliases"]]:
            k = _norm(a)
            if k:
                out.append((k, d["id"]))
    return sorted(out, key=lambda x: -len(x[0]))  # longest names first: "onion dosa" before "dosa"


def match_dish(text: str) -> str | None:
    t = f" {_norm(text)} "
    for k, did in _alias_index():
        if f" {k} " in t or (len(k) > 4 and k in t):
            return did
    return None


# ---- the person ---------------------------------------------------------------------------------------------------------
DIAB = re.compile(r"metformin|glycomet|glucophage|glimepiride|amaryl|gliclazide|sitagliptin|januvia|vildagliptin|galvus|empagliflozin|jardiance|dapagliflozin|insulin|glipizide|teneligliptin", re.I)
LIPID = re.compile(r"atorva|rosuva|simva|statin|fenofibrate", re.I)
BPMED = re.compile(r"amlodipine|telma|telmisartan|losartan|olmesartan|metoprolol|atenolol|ramipril|enalapril|cilnidipine", re.I)
SIG = [("sugar", "high", re.compile(r"glucose|hba1c|a1c|blood sugar|\bgtt\b|tolerance|\bfbs\b|\bppbs\b|\brbs\b", re.I)),
       ("lipids", "high", re.compile(r"\bldl\b|triglycer|total cholesterol|^cholesterol", re.I)),
       ("iron", "low", re.compile(r"haemoglobin|hemoglobin|^hb\b|\bhgb\b|ferritin", re.I)),
       ("vitd", "low", re.compile(r"vitamin d|25.?oh|calciferol", re.I)),
       ("b12", "low", re.compile(r"b12|cobalamin", re.I)),
       ("uric", "high", re.compile(r"uric acid", re.I)),
       ("kidney", "any", re.compile(r"creatinine|\burea\b|\bbun\b|egfr", re.I))]
SIG_TEXT = {"sugar": ("Steady-sugar plates", "Dal or protein with every carb, more fibre, fewer sweets and juices"),
            "lipids": ("Less fried food", "Steamed and grilled first, more fibre, nuts and seeds in small amounts"),
            "iron": ("Iron-rich foods", "Greens and dals with lemon or amla; tea and coffee away from meals"),
            "vitd": ("Vitamin D foods", "Eggs, fish, milk and curd; some morning sun"),
            "b12": ("B12 foods", "Curd, milk, eggs, fish"),
            "uric": ("Fewer sweet drinks", "Go easy on sweet drinks and organ meats"),
            "kidney": ("No high-protein push", "Ask your doctor before any protein target")}


def _records(db: Session, pid: str, kind: str, since: str = "") -> list[dict]:
    q = select(HealthRecord).where(HealthRecord.person_id == pid, HealthRecord.kind == kind)
    if since:
        q = q.where(HealthRecord.day >= since)
    out = []
    for x in db.scalars(q.order_by(HealthRecord.created.desc()).limit(600)):
        d = decrypt(x.blob) or {}
        out.append({"id": x.id, "day": x.day, "created": x.created, **d})
    return out


def signals(db: Session, pid: str) -> list[dict]:
    """The latest value the lab itself marked, per food-related marker. Nothing the app judged on its own."""
    best: dict[str, dict] = {}
    for rep in _records(db, pid, "report"):
        for f in rep.get("findings") or []:
            flag = str(f.get("flag") or "").lower()
            if flag not in ("high", "low"):
                continue
            test = str(f.get("test") or "")
            for key, want, rx in SIG:
                if rx.search(test) and (want == "any" or want == flag):
                    cur = best.get(key)
                    day = rep.get("day") or ""
                    if not cur or day > cur["day"]:
                        best[key] = {"key": key, "test": test, "value": f.get("value"), "unit": f.get("unit") or "", "flag": flag, "day": day,
                                     "focus": SIG_TEXT[key][0], "how": SIG_TEXT[key][1]}
                    break
    order = [k for k, _, _ in SIG]
    return sorted(best.values(), key=lambda s: order.index(s["key"]))


def facts(db: Session, p: Person) -> dict:
    pr = profile(p)
    a = age(pr.get("dob", ""))
    try:
        h = float(pr.get("height") or 0)
        w = float(pr.get("weight") or 0)
    except ValueError:
        h = w = 0.0
    bmi = round(w / ((h / 100) ** 2), 1) if h > 50 and w > 2 else None
    pg = active_pregnancy(db, p.id)
    stage = (pg or {}).get("stage") or ""
    meds = [str(m.get("name") or "") for m in _records(db, p.id, "med") if m.get("active") is not False]
    return {"age": a, "sex": pr.get("sex", ""), "height": h or None, "weight": w or None, "bmi": bmi,
            "allergies": pr.get("allergies", "") or "", "conditions": pr.get("conditions", "") or "",
            "pregnant": stage == "pregnant", "week": (pg or {}).get("week"), "after": stage == "after",
            "kid": a is not None and a < 13, "teen": a is not None and 13 <= a < 18, "elder": a is not None and a >= 65,
            "diab_meds": any(DIAB.search(m) for m in meds), "lipid_meds": any(LIPID.search(m) for m in meds),
            "bp_meds": any(BPMED.search(m) for m in meds), "meds": meds}


def allowed_modes(f: dict) -> list[str]:
    if f["pregnant"]:
        return ["preg"]
    if f["kid"]:
        return ["growth"]
    if f["after"]:
        return ["mother"]
    if f["bmi"] is not None and f["bmi"] < 18.5:
        return ["eat", "gainw"]
    if f["teen"]:
        return ["eat"]
    if f["elder"]:
        return ["eat", "strength"]
    return ["eat", "lose", "gain"]


def diet_profile(db: Session, pid: str) -> dict:
    rows = _records(db, pid, "diet")
    return rows[0] if rows else {}


def bmr(f: dict) -> float | None:
    if not (f["weight"] and f["height"] and f["age"] is not None and f["sex"] in ("male", "female")):
        return None
    return 10 * f["weight"] + 6.25 * f["height"] - 5 * f["age"] + (5 if f["sex"] == "male" else -161)


def targets(f: dict, prof: dict, sig: list[dict]) -> dict:
    """kcal and protein for the day, or None where this profile gets plate parts instead of numbers."""
    mode = prof.get("mode") or "eat"
    if mode not in allowed_modes(f):
        mode = allowed_modes(f)[0]
    if mode in ("preg", "growth", "mother") or f["kid"]:
        return {"mode": mode, "kcal": None, "protein": None, "bmr": None, "need": None, "plate": True}
    b = bmr(f)
    if b is None:
        return {"mode": mode, "kcal": None, "protein": None, "bmr": None, "need": None, "plate": False}
    need = b * ACTIVITY.get(prof.get("activity") or "sit", 1.2)
    kcal = max(need - 500, b) if mode == "lose" else need + 250 if mode in ("gain", "gainw") else need
    kidney = any(s["key"] == "kidney" for s in sig)
    per_kg = 0.83 if (kidney or mode not in ("gain", "strength")) else 1.2
    return {"mode": mode, "kcal": int(round(kcal / 10) * 10), "protein": int(round(per_kg * (f["weight"] or 0))),
            "bmr": int(round(b / 10) * 10), "need": int(round(need / 10) * 10), "plate": False}


def route(f: dict, sig: list[dict]) -> dict:
    """Who makes the full plan: the app (general ideas), a registered dietitian, or the doctor."""
    keys = {s["key"] for s in sig}
    if f["pregnant"] and "sugar" in keys:
        return {"who": "doctor", "why": "In pregnancy, your doctor reads the sugar result and decides any food changes."}
    if f["kid"]:
        return {"who": "self", "why": ""}
    if (keys & {"sugar"} and f["diab_meds"]) or (keys & {"lipids"} and f["lipid_meds"]) or "kidney" in keys or f["bp_meds"] and keys:
        return {"who": "dietitian", "why": "You take medicine for this, so your full plan comes from a registered dietitian."}
    return {"who": "self", "why": ""}


ALLERGY_WORDS = {"peanut": r"peanut|groundnut|nilakadalai", "nuts": r"(?<!pea)(?<!ground)\bnuts?\b|tree nut|cashew|almond|walnut|pista",
                 "milk": r"milk|dairy|lactose|\bcurd|paneer", "egg": r"\beggs?\b", "fish": r"fish|seafood|prawn|shellfish",
                 "gluten": r"gluten|wheat|celiac|coeliac", "soy": r"\bsoy", "sesame": r"sesame|gingelly|\btil\b"}


def _allergic(allergies: str, d: dict) -> list[str]:
    a = allergies.lower()
    if not a.strip() or re.fullmatch(r"\s*(none|nil|no|no known allergies|nka|-)\s*", a):
        return []
    return [x for x in d["allergens"] if re.search(ALLERGY_WORDS.get(x, re.escape(x)), a)]


def style_ok(style: str, d: dict) -> bool:
    t = set(d["tags"])
    if style == "veg":
        return d["style"] in ("veg", "vegan")
    if style == "egg":
        return d["style"] in ("veg", "vegan", "egg")
    if style == "vegan":
        return d["style"] == "vegan"
    if style == "jain":
        return d["style"] in ("veg", "vegan") and "rootveg" not in t
    return True


def fit(d: dict, f: dict, prof: dict, sig: list[dict]) -> dict:
    """Good fit / Okay / Go easy / Not for you, with the reasons in plain words."""
    t, keys, why, cons = set(d["tags"]), {s["key"] for s in sig}, [], []
    al = _allergic(f["allergies"], d)
    if al:
        return {"fit": "no", "why": [], "consider": [f"Contains {', '.join(al)}: on your allergy list"]}
    if not style_ok(prof.get("style") or "", d):
        return {"fit": "no", "why": [], "consider": ["Not your food style"]}
    mode = targets(f, prof, sig)["mode"]
    if "sugar" in keys:
        if "dal" in t and d["protein"] >= 7:
            why.append(("Protein with the carb", "dal slows the sugar rise"))
        if d["gi"] in ("low", "medium"):
            why.append((f"{d['gi'].title()} glycaemic index", "measured for this dish in an Indian study"))
        if "sweet" in t:
            cons.append(("Sweet", "go easy, for your sugar mark"))
        if d["gi"] == "high":
            cons.append(("High glycaemic index", "measured in an Indian study"))
        elif "rice" in t and "dal" not in t and d["carbs"] >= 40:
            cons.append(("Mostly rice", "add dal and vegetables, less rice"))
    if "lipids" in keys:
        if "fried" in t:
            cons.append(("Fried", "go easy, for your cholesterol mark"))
        elif "coconut" in t and d["fat"] >= 9:
            cons.append(("Coconut", "keep to 1 katori, for your cholesterol mark"))
        if d["fibre"] >= 5 and "fried" not in t:
            why.append(("Fibre", "helps keep cholesterol in check"))
    if "iron" in keys and (t & {"greens", "dal", "meat", "fish", "egg"}):
        why.append(("Iron foods", "for your haemoglobin mark"))
    if "vitd" in keys and (t & {"egg", "fish", "dairy"}):
        why.append(("Vitamin D food", "for your vitamin D mark"))
    if "b12" in keys and (t & {"egg", "fish", "dairy", "meat"}):
        why.append(("B12 food", "for your B12 mark"))
    if "uric" in keys and ("organ" in t or ("sweet" in t and "dairy" not in t)):
        cons.append(("Sweet or organ meat", "go easy, for your uric acid mark"))
    if mode in ("lose",) and ("fried" in t or "sweet" in t):
        cons.append(("Fried or sweet", "small portion on a lose-weight day"))
    if mode in ("gain", "gainw", "strength") and d["protein"] >= 12 and "kidney" not in keys:
        why.append(("Protein", f"{d['protein']:g} g from real food"))
    if f["pregnant"] and (t & {"dal", "greens", "dairy", "fruit", "egg", "fish"}):
        why.append(("Good in pregnancy", "dal, greens, milk or fruit"))
    if not why and d["fibre"] >= 4 and "fried" not in t:
        why.append(("Fibre", f"{d['fibre']:g} g a serving"))
    if not why and d["protein"] >= 10 and "fried" not in t:
        why.append(("Protein", f"{d['protein']:g} g a serving"))
    level = "good" if why and not cons else "easy" if cons and not why else "okay"
    if level == "okay" and why and cons and dish_score(d) in ("Super", "High"):
        level = "good"
    return {"fit": level, "why": [{"t": a, "s": b} for a, b in why[:3]], "consider": [{"t": a, "s": b} for a, b in cons[:2]]}


def dish_card(d: dict, f: dict | None = None, prof: dict | None = None, sig: list | None = None, full: bool = False) -> dict:
    out = {k: d[k] for k in ("id", "name", "ta", "slots", "serving", "kcal", "protein", "carbs", "fat", "fibre", "tags", "groups", "gi", "style")}
    out["score"] = dish_score(d)
    if f is not None:
        out.update(fit(d, f, prof or {}, sig or []))
    if full:
        out.update({k: d[k] for k in ("ingredients", "steps", "videos", "allergens", "aliases")})
    return out


# ---- endpoints: the dish library ----------------------------------------------------------------------------------------
def _ctx(db: Session, u: User, pid: str, need: str = "all"):
    p, a = person_or_404(db, u, pid, need)
    f = facts(db, p)
    return p, a, f, diet_profile(db, p.id), signals(db, p.id)


@r.get("/dishes")
def dishes(pid: str = "", q: str = "", slot: str = "", goal: str = "", u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    ctx = _ctx(db, u, pid) if pid else None
    rows = library()["dishes"]
    if slot in SLOTS:
        rows = [d for d in rows if slot in d["slots"]]
    if q.strip():
        k = _norm(q)
        rows = [d for d in rows if k in _norm(" ".join([d["name"], d["ta"], *d["aliases"], *d["ingredients"]]))]
    out = [dish_card(d, *(ctx[2:5] if ctx else (None, None, None))) for d in rows]
    if goal == "sugar":
        out = [x for x in out if "sweet" not in x["tags"] and x["gi"] != "high" and ("dal" in x["tags"] or x["fibre"] >= 4)]
    elif goal == "protein":
        out = [x for x in out if x["protein"] >= 12]
    elif goal == "lowoil":
        out = [x for x in out if "fried" not in x["tags"] and x["fat"] <= 6]
    if ctx:
        rank = {"good": 0, "okay": 1, "easy": 2, "no": 3}
        out.sort(key=lambda x: (rank[x["fit"]], -x["protein"]))
    return {"dishes": out, "region": library()["region"], "reviewed": library()["reviewed"]}


@r.get("/dishes/{did}")
def dish_detail(did: str, pid: str = "", u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    d = dish(did)
    if not d:
        raise HTTPException(404, "Not found")
    ctx = _ctx(db, u, pid) if pid else None
    out = dish_card(d, *(ctx[2:5] if ctx else (None, None, None)), full=True)
    if ctx and ctx[2]["kid"]:
        out["kcal"] = None
    return out


# ---- endpoints: the person's diet mode ----------------------------------------------------------------------------------
class ProfileIn(BaseModel):
    mode: str = "eat"
    style: str = ""
    fasting: list[str] = Field(default_factory=list)
    cuisines: list[str] = Field(default_factory=list)
    activity: str = "sit"
    goal: float | None = None
    on: bool = True   # diet mode: while on, Food sits in the tab bar; off keeps the settings and every logged meal


def summary(db: Session, p: Person, f: dict, prof: dict, sig: list[dict]) -> dict:
    tg = targets(f, prof, sig)
    return {"profile": prof or None, "allowed": [{"key": k, "name": MODES[k]} for k in allowed_modes(f)], "mode": tg["mode"], "modeName": MODES[tg["mode"]],
            "targets": tg, "bmi": f["bmi"], "height": f["height"], "weight": f["weight"], "age": f["age"], "sex": f["sex"],
            "pregnant": f["pregnant"], "week": f["week"], "kid": f["kid"], "allergies": f["allergies"],
            "signals": sig, "route": route(f, sig), "region": library()["region"]}


@r.get("/{pid}/profile")
def get_profile(pid: str, u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    p, a, f, prof, sig = _ctx(db, u, pid)
    return summary(db, p, f, prof, sig)


@r.put("/{pid}/profile")
def set_profile(pid: str, body: ProfileIn, request: Request, u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    limit(request, "foodprof", 30, 600)
    p, a, f, prof, sig = _ctx(db, u, pid)
    if not a.writer:
        raise HTTPException(403, "Only they can change this")
    ok = allowed_modes(f)
    if body.mode not in ok:
        raise HTTPException(422, f"{MODES.get(body.mode, 'That mode')} isn't offered for this profile.")
    if body.style and body.style not in STYLES:
        raise HTTPException(422, "Unknown food style")
    if body.activity not in ACTIVITY:
        raise HTTPException(422, "Unknown activity")
    data = {"mode": body.mode, "style": body.style, "fasting": [x for x in body.fasting if x in ("mon", "tue", "wed", "thu", "fri", "sat", "sun", "ekadashi")][:8],
            "cuisines": [re.sub(r"[^A-Za-z .-]", "", c)[:30] for c in body.cuisines if c.strip()][:3], "activity": body.activity, "on": bool(body.on)}
    if body.goal is not None and body.mode in ("lose", "gain", "gainw"):
        g = round(float(body.goal), 1)
        if not 30 <= g <= 200:
            raise HTTPException(422, "Check the goal weight")
        if body.mode == "lose" and f["height"] and g / ((f["height"] / 100) ** 2) < 18.5:
            raise HTTPException(422, "That goal is below a healthy weight for your height. Pick a higher one.")
        data["goal"] = g
    row = db.scalar(select(HealthRecord).where(HealthRecord.person_id == p.id, HealthRecord.kind == "diet").order_by(HealthRecord.created.desc()))
    if row:
        row.blob = encrypt(data)
        from .models import now
        row.updated = now()
    else:
        db.add(HealthRecord(person_id=p.id, kind="diet", blob=encrypt(data), day=_dt.date.today().isoformat(), by_user=u.id))
    db.commit()
    return summary(db, p, f, data, sig)


# ---- endpoints: the day -------------------------------------------------------------------------------------------------
class ItemIn(BaseModel):
    id: str = ""
    name: str = Field("", max_length=80)
    qty: float = 1
    kcal: list[float] = Field(default_factory=list)
    protein: float = 0
    fibre: float = 0


class MealIn(BaseModel):
    day: str
    slot: str
    time: str = ""
    items: list[ItemIn]
    source: str = "tap"
    oil: str = "normal"


def _item(it: ItemIn, oil: str = "normal") -> dict:
    d = dish(it.id) if it.id else None
    q = max(0.25, min(6.0, float(it.qty or 1)))
    if d:
        k = 0.9 if oil == "less" and d["fat"] >= 5 else 1.12 if oil == "more" and d["fat"] >= 5 else 1.0
        return {"id": d["id"], "name": d["name"], "qty": q, "serving": d["serving"], "kcal": [round(d["kcal"][0] * q * k), round(d["kcal"][1] * q * k)],
                "protein": round(d["protein"] * q, 1), "fibre": round(d["fibre"] * q, 1), "groups": d["groups"], "tags": d["tags"]}
    lo, hi = (it.kcal + [0, 0])[:2] if it.kcal else (0, 0)
    return {"id": "", "name": re.sub(r"\s+", " ", it.name).strip()[:80] or "Food", "qty": q, "serving": "", "kcal": [max(0, round(lo)), max(0, round(hi or lo))],
            "protein": max(0.0, round(it.protein, 1)), "fibre": max(0.0, round(it.fibre, 1)), "groups": [], "tags": [], "estimated": True}


@r.post("/{pid}/meals")
def add_meal(pid: str, body: MealIn, request: Request, u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    limit(request, "foodmeal", 120, 600)
    p, a = person_or_404(db, u, pid, "all")
    if not a.writer:
        raise HTTPException(403, "Only they can add this")
    if body.slot not in SLOTS or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", body.day) or not (1 <= len(body.items) <= 12):
        raise HTTPException(422, "Check the meal and try again")
    if body.time and not re.fullmatch(r"\d{2}:\d{2}", body.time):
        raise HTTPException(422, "Check the time")
    data = {"slot": body.slot, "time": body.time, "items": [_item(i, body.oil) for i in body.items], "oil": body.oil if body.oil in ("less", "more") else "normal", "source": body.source if body.source in ("tap", "photo", "voice", "text", "plan", "whatsapp") else "tap"}
    x = HealthRecord(person_id=p.id, kind="meal", blob=encrypt(data), day=body.day, by_user=u.id)
    db.add(x)
    db.commit()
    return {"id": x.id, "day": x.day, **data}


@r.delete("/meals/{rid}")
def del_meal(rid: str, u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    x = db.get(HealthRecord, rid)
    if not x or x.kind != "meal":
        raise HTTPException(404, "Not found")
    p, a = person_or_404(db, u, x.person_id, "all")
    if not a.writer:
        raise HTTPException(403, "Only they can change this")
    db.delete(x)
    db.commit()
    return {"ok": True}


def _streak(days_logged: set[str], today: _dt.date) -> dict:
    """Days in a row with a meal logged; a single missed day uses a freeze (two a month) instead of resetting."""
    n, freezes, d, used = 0, 2, today, 0
    if today.isoformat() not in days_logged:
        d = today - _dt.timedelta(days=1)          # today isn't over yet
    while True:
        if d.isoformat() in days_logged:
            n += 1
        elif freezes > 0 and (d - _dt.timedelta(days=1)).isoformat() in days_logged and n > 0:
            freezes -= 1
            used += 1
        else:
            break
        d -= _dt.timedelta(days=1)
        if n > 400:
            break
    return {"days": n, "freezesLeft": max(0, 2 - used)}


def _parts(items: list[dict]) -> dict:
    have = {g: False for g in GROUPS}
    for it in items:
        for g in it.get("groups") or []:
            if g in have:
                have[g] = True
    return have


def _ideas(f: dict, prof: dict, sig: list[dict], slot: str, left: float | None, seed: int, n: int = 3) -> list[dict]:
    rows = [d for d in library()["dishes"] if slot in d["slots"] and d["groups"]]
    cards = [dish_card(d, f, prof, sig) for d in rows]
    cards = [c for c in cards if c["fit"] == "good"] or [c for c in cards if c["fit"] == "okay"]
    if left is not None and left > 0:
        cards = [c for c in cards if c["kcal"][0] <= left] or cards
    if not cards:
        return []
    k = seed % len(cards)
    return (cards[k:] + cards[:k])[:n]


@r.get("/{pid}/day")
def day_view(pid: str, day: str = "", hour: int = -1, u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    p, a, f, prof, sig = _ctx(db, u, pid)
    today = _dt.date.fromisoformat(day) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day or "") else _dt.date.today()
    since = (today - _dt.timedelta(days=70)).isoformat()
    allm = _records(db, p.id, "meal", since)
    meals = sorted([m for m in allm if m["day"] == today.isoformat()], key=lambda m: (SLOTS.index(m.get("slot", "snack")), m.get("time", "")))
    items = [it for m in meals for it in m.get("items") or []]
    lo = sum(it["kcal"][0] for it in items)
    hi = sum(it["kcal"][1] for it in items)
    prot = round(sum(it.get("protein", 0) for it in items), 1)
    tg = targets(f, prof, sig)
    mid = (lo + hi) / 2
    left = (tg["kcal"] - mid) if tg["kcal"] else None
    moved = sum(int((x.get("min") or 0)) for x in _records(db, p.id, "activity", today.isoformat()) if x["day"] == today.isoformat())
    week0 = today - _dt.timedelta(days=today.weekday())
    wk_min = sum(int((x.get("min") or 0)) for x in _records(db, p.id, "activity", week0.isoformat()))
    hr = hour if 0 <= hour <= 23 else _dt.datetime.now().hour   # the phone's own hour: the server may run in UTC
    now_slot = "breakfast" if hr < 11 else "lunch" if hr < 16 else "snack" if hr < 18 else "dinner"
    next_slot = next((s for s in SLOTS[SLOTS.index(now_slot):] if not any(m.get("slot") == s for m in meals)), "dinner")
    ideas = _ideas(f, prof, sig, next_slot, left, today.toordinal())
    if f["kid"]:
        for c in ideas:
            c["kcal"] = None
    nudge = ""
    parts = _parts(items)
    if tg["plate"]:
        miss = [GROUP_NAME[g] for g in GROUPS if not parts[g]]
        nudge = f"Still to add today: {', '.join(miss[:2]).lower()}." if miss else "Every plate part is in today."
    elif tg["protein"] and prot < tg["protein"] * 0.6 and meals:
        nudge = "Add dal, sundal, curd or an egg for protein at your next meal."
    return {"day": today.isoformat(), "meals": meals, "kcal": [lo, hi], "protein": prot, "targets": tg, "left": None if left is None else int(round(left)),
            "parts": parts, "moved": moved, "weekMin": wk_min, "streak": _streak({m["day"] for m in allm}, today),
            "nextSlot": next_slot, "ideas": ideas, "nudge": nudge, "summary": summary(db, p, f, prof, sig),
            "week": _week_pattern(allm, today)}


def _week_pattern(allm: list[dict], today: _dt.date) -> dict:
    """Last 7 days from the log: days with sweets, days with dal, fried items. Plain counts; no claims about causes."""
    days = {(today - _dt.timedelta(days=i)).isoformat() for i in range(1, 8)}
    sweet, dal, fried = set(), set(), 0
    for m in allm:
        if m["day"] not in days:
            continue
        for it in m.get("items") or []:
            t = set(it.get("tags") or [])
            if "sweet" in t:
                sweet.add(m["day"])
            if "dal" in t:
                dal.add(m["day"])
            if "fried" in t:
                fried += 1
    logged = len({m["day"] for m in allm if m["day"] in days})
    return {"logged": logged, "sweetDays": len(sweet), "dalDays": len(dal), "fried": fried}


@r.get("/{pid}/week")
def week_ideas(pid: str, start: str = "", u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    p, a, f, prof, sig = _ctx(db, u, pid)
    d0 = _dt.date.fromisoformat(start) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", start or "") else _dt.date.today()
    days = []
    for i in range(7):
        d = d0 + _dt.timedelta(days=i)
        row = {"day": d.isoformat(), "meals": {}}
        for j, s in enumerate(SLOTS):
            pick = _ideas(f, prof, sig, s, None, d.toordinal() * 7 + j, 1)
            row["meals"][s] = pick[0] if pick else None
            if f["kid"] and row["meals"][s]:
                row["meals"][s]["kcal"] = None
        days.append(row)
    return {"days": days, "route": route(f, sig), "signals": sig}


# ---- the family kitchen -------------------------------------------------------------------------------------------------
def _plate_note(f: dict, mode: str, sig: list[dict], dishes_in: list[dict], style: str = "") -> str:
    keys = {s["key"] for s in sig}
    t = set(x for d in dishes_in for x in d["tags"])
    if f["kid"] and (f["age"] or 0) < 2:
        return "Soft and mashed; take a portion out before adding chilli"
    if f["kid"]:
        return "A smaller plate of the same food"
    if f["pregnant"]:
        base = "Rice as her doctor advised" if "sugar" in keys and "rice" in t else "A full plate"
        return base + " · an extra katori of dal" + (" · curd" if "dairy" in t else "")
    if mode == "lose":
        return ("1 katori rice · " if "rice" in t else "") + "extra vegetables"
    if mode in ("gain", "gainw", "strength"):
        return "An extra katori of dal" + ("" if style in ("veg", "vegan", "jain") else " or an egg")
    if "sugar" in keys:
        return "Dal first, then a small katori of rice" if "rice" in t else "Dal and vegetables first"
    if f["elder"]:
        return "Softer, with less salt"
    return "As usual"


@r.get("/family")
def family_kitchen(slot: str = "dinner", day: str = "", u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    if not u.household_id:
        raise HTTPException(404, "Not found")
    slot = slot if slot in SLOTS else "dinner"
    from .people import access
    ppl = []
    for p in db.scalars(select(Person).where(Person.household_id == u.household_id)):
        if p.removed:
            continue
        a = access(db, u, p)
        if not a.can("all"):
            continue
        f = facts(db, p)
        prof = diet_profile(db, p.id)
        sig = signals(db, p.id)
        ppl.append((p, f, prof, sig))
    if not ppl:
        return {"sets": [], "people": []}
    d0 = _dt.date.fromisoformat(day) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day or "") else _dt.date.today()
    good = []
    for s in library()["sets"]:
        if slot not in s["slots"]:
            continue
        ds = [dish(x) for x in s["dishes"]]
        ok = True
        for p, f, prof, sig in ppl:
            for d in ds:
                if fit(d, f, prof, sig)["fit"] == "no":
                    ok = False
        if ok:
            good.append((s, ds))
    if not good:
        return {"sets": [], "people": [{"id": p.id} for p, *_ in ppl]}
    k = d0.toordinal() % len(good)
    order = good[k:] + good[:k]
    out = []
    for s, ds in order[:4]:
        out.append({"id": s["id"], "name": s["name"], "mins": s["mins"], "dishes": [dish_card(d) for d in ds],
                    "plates": [{"id": p.id, "note": _plate_note(f, targets(f, prof, sig)["mode"], sig, ds, prof.get("style") or ""), "mode": MODES[targets(f, prof, sig)["mode"]]} for p, f, prof, sig in ppl]})
    tip = ""
    if any(f["pregnant"] for _, f, _, _ in ppl) and any("dal" in d["tags"] for d in order[0][1]):
        tip = "Make 1½ cups of dal instead of 1, so the extra katori comes from the same pot."
    elif any(f["kid"] and (f["age"] or 0) < 2 for _, f, _, _ in ppl):
        tip = "Take the baby's portion out before adding chilli and salt."
    return {"sets": out, "tip": tip}


# ---- reading a meal: words first (free, on the server), photo through the AI with consent ------------------------------
NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "half": 0.5, "ஒன்று": 1, "ஒரு": 1, "ரெண்டு": 2, "இரண்டு": 2, "மூணு": 3, "மூன்று": 3, "நாலு": 4, "நான்கு": 4}


def read_words(text: str) -> list[dict]:
    out = []
    for part in re.split(r",|\band\b|\+|&|மற்றும்|\n", text or ""):
        part = part.strip()
        if not part:
            continue
        qty = 1.0
        m = re.search(r"(\d+(?:\.\d+)?)", part)
        if m:
            qty = float(m.group(1))
        else:
            for w, n in NUM.items():
                if re.search(rf"(^|\s){re.escape(w)}(\s|$)", part.lower()):
                    qty = n
                    break
        did = match_dish(part)
        if did:
            d = dish(did)
            unit_n = re.match(r"(\d+(?:\.\d+)?|½)", d["serving"])
            per = 2.0 if unit_n and unit_n.group(1) == "2" else 1.0
            if m or any(re.search(rf"(^|\s){re.escape(w)}(\s|$)", part.lower()) for w in NUM):
                qty = qty / per if per > 1 else qty
            out.append({"id": did, "name": d["name"], "qty": round(max(0.25, min(6, qty)), 2), "said": part})
        else:
            out.append({"id": "", "name": part[:60], "qty": 1, "said": part, "unknown": True})
    return out


PHOTO_SYSTEM = """You look at one photo of a home meal in India and list the foods on the plate.
Return JSON only: {"items":[{"name":"short English dish name, e.g. idli, sambar, beans poriyal, rice","portion":number,"unit":"katori|piece|cup|glass|ladle|tbsp","kcal_low":number,"kcal_high":number,"protein_g":number}],"photo_issue":"" or "blurry|too_dark|not_food|cut_off"}
Portions: estimate in Indian home units. Calories as a low-high range for the portion you see. Never guess hidden items. No advice."""


@r.post("/{pid}/read")
async def read_meal(pid: str, request: Request, text: str = Form(""), photo: UploadFile | None = File(None),
                    u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    limit(request, "foodread", 40, 600)
    p, a = person_or_404(db, u, pid, "all")
    if not a.writer:
        raise HTTPException(403, "Only they can add this")
    if text.strip() and not photo:
        items = read_words(text)
        unknown = [x for x in items if x.get("unknown")]
        return {"items": items, "engine": "words", "unknown": len(unknown)}
    if not photo:
        raise HTTPException(422, "Send a photo or say what you ate")
    c = ai_consent(db, u.id)
    if c is False:
        raise HTTPException(403, AI_OFF)
    if c is None:
        raise HTTPException(428, AI_ASK)
    data = await photo.read()
    if len(data) > 8 * 1024 * 1024:
        raise HTTPException(413, "That photo is too large")
    mime = photo.content_type or "image/jpeg"
    if not mime.startswith("image/"):
        raise HTTPException(415, "Send a photo")
    from . import ai as AI
    if not AI.available():
        return {"items": [], "engine": "off", "issue": "off"}
    try:
        resp = AI.create(max_tokens=800, system=PHOTO_SYSTEM, messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": mime, "data": base64.b64encode(data).decode()}},
            {"type": "text", "text": "Region: Tamil Nadu. List the foods now."}]}])
        raw = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
        j = json.loads(raw[raw.find("{"): raw.rfind("}") + 1])
    except Exception:  # noqa: BLE001 — the person types it instead; nothing was stored
        return {"items": [], "engine": "ai", "issue": "unreadable"}
    finally:
        del data
    out = []
    for it in (j.get("items") or [])[:10]:
        nm = str(it.get("name") or "").strip()[:60]
        if not nm:
            continue
        did = match_dish(nm)
        try:
            lo, hi = float(it.get("kcal_low") or 0), float(it.get("kcal_high") or 0)
            portion = float(it.get("portion") or 1)
        except (TypeError, ValueError):
            lo = hi = 0.0
            portion = 1.0
        if did:
            d = dish(did)
            q = 1.0
            if d["kcal"][1] > 0 and hi > 0:
                q = max(0.5, min(3.0, round(((lo + hi) / 2) / (sum(d["kcal"]) / 2) * 2) / 2))
            out.append({"id": did, "name": d["name"], "qty": q})
        else:
            out.append({"id": "", "name": nm, "qty": 1, "kcal": [round(lo), round(hi or lo)], "protein": float(it.get("protein_g") or 0),
                        "portion": f"{portion:g} {it.get('unit') or ''}".strip(), "estimated": True})
    issue = str(j.get("photo_issue") or "")
    return {"items": out, "engine": "ai", "issue": issue if issue in ("blurry", "too_dark", "not_food", "cut_off") else ""}


# ---- minutes moved ------------------------------------------------------------------------------------------------------
class MoveIn(BaseModel):
    minutes: int = Field(ge=1, le=240)
    routine: str = Field("", max_length=60)
    strength: bool = False


@r.post("/{pid}/move")
def add_move(pid: str, body: MoveIn, request: Request, u: User = Depends(need_user), db: Session = Depends(get_db, scope="function")):
    limit(request, "foodmove", 60, 600)
    p, a = person_or_404(db, u, pid, "all")
    if not a.writer:
        raise HTTPException(403, "Only they can add this")
    data = {"min": body.minutes, "game": body.routine or "Move session", "strength": bool(body.strength)}
    x = HealthRecord(person_id=p.id, kind="activity", blob=encrypt(data), day=_dt.date.today().isoformat(), by_user=u.id)
    db.add(x)
    db.commit()
    return {"id": x.id, **data}
