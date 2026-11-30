"""Food & Move: diet modes per profile, safe targets, fit from the lab's own marks, meals, family kitchen.
Run: python -m pytest -q tests/test_food.py"""
import datetime as dt
import os
import uuid
from pathlib import Path

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_food.db"

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
from api.db import session  # noqa: E402
from api.family import encrypt  # noqa: E402
from api.models import HealthRecord  # noqa: E402
from api import food  # noqa: E402

H = {"x-tht": "1"}
ADULT = {"dob": "1997-03-15", "sex": "male", "blood": "O+", "height": "157", "weight": "65", "allergies": ""}


def person(name, profile=None):
    c = TestClient(server.app)
    c.__enter__()
    c.headers.update(H)
    u = uuid.uuid4().hex[:8]
    r = c.post("/api/v1/auth/signup/start", json={"name": name, "email": f"{u}@example.com", "phone": "9" + str(uuid.uuid4().int)[-9:].zfill(9), "password": "Zq!8vB#2mLp@9xT", "terms": True})
    r = c.post("/api/v1/auth/signup/verify", json={"flow": r.json()["flow"], "code": r.json()["demo"]})
    assert r.status_code == 200, r.text
    c.pid = c.post("/api/v2/people", json={"name": name, "profile": profile or ADULT}).json()["id"]
    return c


def add(pid, kind, data, day=None):
    with session() as db:
        db.add(HealthRecord(person_id=pid, kind=kind, blob=encrypt(data), day=day or dt.date.today().isoformat(), by_user=""))
        db.commit()


def test_library_and_scores():
    lib = food.library()
    assert len(lib["dishes"]) >= 50 and all(d["kcal"][0] <= d["kcal"][1] for d in lib["dishes"])
    assert food.dish_score(food.dish("adai")) in ("Super", "High")
    assert food.dish_score(food.dish("murukku")) == "Low"
    assert food.match_dish("two idli") == "idli" and food.match_dish("onion dosa") == "onion-dosa"
    assert food.match_dish("ரெண்டு இட்லி") == "idli"
    items = food.read_words("2 idli, sambar, coconut chutney")
    assert [i["id"] for i in items][:3] == ["idli", "sambar", "coconut-chutney"] and items[0]["qty"] == 1


def test_modes_targets_and_never_below_resting():
    c = person("Prasanna")
    j = c.get(f"/api/v2/food/{c.pid}/profile").json()
    assert [m["key"] for m in j["allowed"]] == ["eat", "lose", "gain"] and j["bmi"] == 26.4
    j = c.put(f"/api/v2/food/{c.pid}/profile", json={"mode": "lose", "style": "nonveg", "activity": "sit"}).json()
    t = j["targets"]
    assert t["kcal"] >= t["bmr"] and t["kcal"] == 1490  # 1789 - 500 = 1289 would go below the resting 1491
    assert c.put(f"/api/v2/food/{c.pid}/profile", json={"mode": "preg"}).status_code == 422


def test_low_bmi_gets_no_weight_loss_and_kids_get_plates():
    c = person("Thin", {**ADULT, "weight": "42"})
    j = c.get(f"/api/v2/food/{c.pid}/profile").json()
    assert "lose" not in [m["key"] for m in j["allowed"]]
    assert c.put(f"/api/v2/food/{c.pid}/profile", json={"mode": "lose"}).status_code == 422
    kid = c.post("/api/v2/people", json={"name": "Baby Krishna", "dependent": True, "profile": {"sex": "male", "dob": "2025-12-01"}}).json()
    j = c.get(f"/api/v2/food/{kid['id']}/profile").json()
    assert [m["key"] for m in j["allowed"]] == ["growth"] and j["targets"]["kcal"] is None and j["targets"]["plate"]
    d = c.get(f"/api/v2/food/{kid['id']}/day").json()
    assert all(x["kcal"] is None for x in d["ideas"])


def test_fit_reads_only_lab_marks_and_routes_to_dietitian():
    c = person("Ravi", {**ADULT, "dob": "1974-03-15", "allergies": "Peanut"})
    add(c.pid, "report", {"findings": [{"test": "HbA1c", "value": 7.4, "unit": "%", "flag": "high"},
                                       {"test": "LDL Cholesterol", "value": 142, "unit": "mg/dL", "flag": "high"},
                                       {"test": "Haemoglobin", "value": 14, "unit": "g/dL", "flag": "normal"}]}, "2026-11-12")
    j = c.get(f"/api/v2/food/{c.pid}/profile").json()
    assert [s["key"] for s in j["signals"]] == ["sugar", "lipids"] and j["route"]["who"] == "self"
    adai = c.get(f"/api/v2/food/dishes/adai?pid={c.pid}").json()
    assert adai["fit"] == "good" and any("glycaemic" in w["t"] for w in adai["why"])
    assert c.get(f"/api/v2/food/dishes/payasam?pid={c.pid}").json()["fit"] == "easy"
    assert c.get(f"/api/v2/food/dishes/lemon-rice?pid={c.pid}").json()["fit"] == "no"  # peanut allergy
    add(c.pid, "med", {"name": "Glycomet 500 SR", "active": True})
    assert c.get(f"/api/v2/food/{c.pid}/profile").json()["route"]["who"] == "dietitian"


def test_pregnancy_with_sugar_mark_goes_to_doctor():
    c = person("Jyothsna", {**ADULT, "sex": "female", "dob": "1998-05-02"})
    assert c.post(f"/api/v2/people/{c.pid}/records", json={"kind": "preg", "data": {"stage": "pregnant", "lmp": "2026-04-21"}}).status_code == 200
    add(c.pid, "report", {"findings": [{"test": "Glucose Tolerance Test", "value": 131, "unit": "mg%", "flag": "high"}]}, "2026-11-27")
    j = c.get(f"/api/v2/food/{c.pid}/profile").json()
    assert j["mode"] == "preg" and j["targets"]["kcal"] is None and j["route"]["who"] == "doctor"


def test_meals_day_streak_and_privacy():
    c = person("Logger")
    today = dt.date.today().isoformat()
    r = c.post(f"/api/v2/food/{c.pid}/meals", json={"day": today, "slot": "breakfast", "time": "08:10", "items": [{"id": "idli-sambar", "qty": 1}], "source": "tap"})
    assert r.status_code == 200 and r.json()["items"][0]["kcal"] == [220, 260]
    c.post(f"/api/v2/food/{c.pid}/meals", json={"day": today, "slot": "lunch", "items": [{"name": "Mystery curry", "kcal": [200, 260], "protein": 8}]})
    d = c.get(f"/api/v2/food/{c.pid}/day").json()
    assert d["kcal"] == [420, 520] and len(d["meals"]) == 2 and d["streak"]["days"] >= 1
    assert c.post(f"/api/v2/people/{c.pid}/records", json={"kind": "meal", "data": {}}).status_code == 422
    assert all(x["kind"] != "meal" for x in c.get(f"/api/v2/people/{c.pid}/records").json())
    other = person("Stranger")
    assert other.get(f"/api/v2/food/{c.pid}/day").status_code in (403, 404)
    rid = d["meals"][0]["id"]
    assert other.delete(f"/api/v2/food/meals/{rid}").status_code in (403, 404)
    assert c.delete(f"/api/v2/food/meals/{rid}").status_code == 200


def test_streak_forgives_one_missed_day():
    t = dt.date(2026, 11, 29)
    logged = {(t - dt.timedelta(days=i)).isoformat() for i in (0, 1, 3, 4)}
    s = food._streak(logged, t)
    assert s["days"] == 4 and s["freezesLeft"] == 1


def test_family_kitchen_and_words():
    c = person("Prasanna")
    kid = c.post("/api/v2/people", json={"name": "Baby Krishna", "dependent": True, "profile": {"sex": "male", "dob": "2025-12-01"}}).json()
    j = c.get("/api/v2/food/family?slot=dinner").json()
    assert j["sets"] and len(j["sets"][0]["plates"]) == 2
    assert any("mashed" in p["note"] for p in j["sets"][0]["plates"] if p["id"] == kid["id"])
    r = c.post(f"/api/v2/food/{c.pid}/read", data={"text": "ரெண்டு இட்லி, சாம்பார்"}).json()
    assert r["engine"] == "words" and [i["id"] for i in r["items"]] == ["idli", "sambar"]
    assert c.post(f"/api/v2/food/{c.pid}/move", json={"minutes": 15, "routine": "Home circuit", "strength": True}).status_code == 200
    assert c.get(f"/api/v2/food/{c.pid}/day").json()["moved"] == 15


# ---------------------------------------------------------------- the app side (web/food.js and its hooks in uh.html)
WEB = Path(__file__).resolve().parents[1] / "web"
FJS = (WEB / "food.js").read_text(encoding="utf-8")
UHH = (WEB / "uh.html").read_text(encoding="utf-8")


def test_food_tab_is_wired_into_the_app():
    assert '<script src="/food.js?v=' in UHH and UHH.index("/food.js?v=") < UHH.index("const TABS5=")
    assert "if(S.tab==='food')h=foodView(p);" in UHH and "if(t==='food')return foodHead(p);" in UHH
    assert "'visits','food'].includes(t))S.tab=t;" in UHH and "RAILTABS=['records','meds','cover','visits','food']" in UHH
    assert "TABS().map(" in UHH and "TABS5.map(" not in UHH   # the tab bar follows Your tabs


def test_nothing_floats_over_the_rows_or_the_body():
    # no floating camera button over the meal rows; the two ways to log sit under the rings
    assert "fd-fab" not in FJS and "Snap a meal" in FJS
    # words about the body sit in their own column beside the cropped render, never over it
    assert "function fdFig(" in FJS and "fdf-col" in FJS and "fd-tag" not in FJS


def test_food_classes_never_borrow_app_styles():
    import re
    for m in re.finditer(r'class="([^"]*)"', FJS):
        for tok in re.split(r"\s+|\$\{[^}]*\}", m.group(1)):
            assert not tok or tok.startswith(("fd", "gbp", "gbt", "tx")), tok   # tx only as the headline's "gbp tx"


def test_first_paint_waits_for_the_first_full_render():
    assert "body.in:not(.rdy) #scroll,body:not(.rdy) #gl,body:not(.rdy) #herobg{visibility:hidden}" in UHH
    assert "renderAll();requestAnimationFrame(()=>document.body.classList.add('rdy'));" in UHH
    assert "setTimeout(()=>document.body.classList.add('rdy'),2500)" in UHH   # never stays hidden


def test_diet_mode_switch_keeps_settings_and_meals():
    c = person("Diet")
    assert c.get(f"/api/v2/food/{c.pid}/profile").json()["profile"] is None          # never set up: diet mode off
    j = c.put(f"/api/v2/food/{c.pid}/profile", json={"mode": "lose", "style": "veg", "activity": "sit", "goal": 60}).json()
    assert j["profile"]["on"] is True and j["profile"]["goal"] == 60
    c.post(f"/api/v2/food/{c.pid}/meals", json={"day": dt.date.today().isoformat(), "slot": "breakfast", "items": [{"id": "idli", "qty": 1}]})
    j = c.put(f"/api/v2/food/{c.pid}/profile", json={"mode": "lose", "style": "veg", "activity": "sit", "goal": 60, "on": False}).json()
    assert j["profile"]["on"] is False and j["profile"]["style"] == "veg" and j["profile"]["goal"] == 60
    assert len(c.get(f"/api/v2/food/{c.pid}/day?day={dt.date.today().isoformat()}").json()["meals"]) == 1   # meals kept


def test_food_tab_follows_diet_mode():
    assert "function fdDietOn()" in FJS and "localStorage.setItem('uh-diet'" in FJS
    assert "if (fdDietOn()) { if (!t.includes('food'))" in FJS and "else if (t.includes('food'))" in FJS
    assert "'Diet mode', fdDietOn() ? 'On' : 'Off', 'openDietMode()'" in FJS
    assert "Show Food in my tab bar" not in FJS and "on: true } });" in FJS
