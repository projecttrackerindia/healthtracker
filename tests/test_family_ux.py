"""Family app upgrade (13 Dec 2026): guided setup, the Today feed's urgent items, visits and tokens that follow
person privacy, the upgraded doctor summary, the slot grid and the ordering flow's front end."""
import os
import re
import uuid
from pathlib import Path

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_family_ux.db"

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402

H = {"x-tht": "1"}
UH = (Path(__file__).resolve().parents[1] / "web" / "uh.html").read_text(encoding="utf-8")
PROFILE = {"dob": "1988-03-12", "sex": "female", "blood": "B+", "allergies": "Penicillin", "conditions": "Type 2 diabetes"}


def _fn(name):
    i = UH.index("function %s(" % name)
    return UH[i:UH.index("\nfunction ", i + 10)]


def person(name, profile=None, make=True):
    c = TestClient(server.app)
    c.__enter__()
    c.headers.update(H)
    u = uuid.uuid4().hex[:8]
    r = c.post("/api/v1/auth/signup/start", json={"name": name, "email": f"{u}@example.com", "phone": "9" + str(uuid.uuid4().int)[-9:].zfill(9), "password": "Zq!8vB#2mLp@9xT", "terms": True})
    assert r.status_code == 200, r.text
    r = c.post("/api/v1/auth/signup/verify", json={"flow": r.json()["flow"], "code": r.json()["demo"]})
    assert r.status_code == 200, r.text
    c.email = f"{u}@example.com"
    if make:
        c.pid = c.post("/api/v2/people", json={"name": name, "profile": profile or PROFILE}).json()["id"]
    return c


def family():
    """Priya owns the household; Ravi joins with his own login and shares nothing; Amma is Priya's dependent."""
    pr = person("Priya")
    ra = person("Ravi", {**PROFILE, "sex": "male", "allergies": ""})
    link = pr.post("/api/v2/household/invite", json={"contact": ra.email, "relation": "Husband"}).json()["link"]
    assert ra.post("/api/v2/household/join", json={"token": link.rsplit("/", 1)[1]}).status_code == 200
    amma = pr.post("/api/v2/people", json={"name": "Amma", "dependent": True, "profile": {"sex": "female", "dob": "1958-01-01"}}).json()["id"]
    pr.key = pr.get("/api/v2/me").json()["hkey"]
    return pr, ra, amma


# ---- 1. guided setup ------------------------------------------------------------------------------------------------
def test_setup_follows_the_records_and_remembers_skips_per_account():
    c = person("Meena")
    s = c.get("/api/v2/me/setup").json()
    assert [x["key"] for x in s["steps"]] == ["family", "report", "med"]
    assert s["done"] == 0 and s["open"] and s["next"] == "family" and s["new"] is True
    assert c.get("/api/v2/me").json()["setup"]["next"] == "family"            # comes with /me: Home needs no extra call
    c.post("/api/v2/people", json={"name": "Kavin", "dependent": True, "profile": {"dob": "2019-02-01", "sex": "male", "relation": "Son"}})
    s = c.put("/api/v2/me/setup", json={"skip": ["report", "nonsense"], "started": True}).json()
    assert s["steps"][0]["done"] and s["steps"][1]["skipped"] and s["next"] == "med" and s["started"]
    assert c.post(f"/api/v2/people/{c.pid}/records", json={"kind": "med", "data": {"name": "Metformin 500 mg", "times": ["08:00"]}}).status_code == 200
    s = c.get("/api/v2/me/setup").json()
    assert s["complete"] and not s["open"] and not s["allDone"]               # a skipped step does not count as done
    s = c.put("/api/v2/me/setup", json={"restart": True}).json()
    assert s["open"] and s["next"] == "report"                                # "set up again" brings the skipped step back
    assert c.post(f"/api/v2/people/{c.pid}/records", json={"kind": "report", "day": "2026-11-01", "data": {"title": "CBC"}}).status_code == 200
    s = c.put("/api/v2/me/setup", json={"celebrated": True}).json()
    assert s["allDone"] and s["celebrated"] and not s["open"]
    s = c.put("/api/v2/me/setup", json={"dismiss": True}).json()
    assert s["dismissed"]


def test_setup_counts_an_invite_and_only_records_the_account_may_write():
    pr, ra, amma = family()
    assert ra.get("/api/v2/me/setup").json()["steps"][0]["done"]             # the family is there for Ravi too
    pr.post(f"/api/v2/people/{pr.pid}/records", json={"kind": "report", "day": "2026-11-01", "data": {"title": "CBC"}})
    assert pr.get("/api/v2/me/setup").json()["steps"][1]["done"]
    assert not ra.get("/api/v2/me/setup").json()["steps"][1]["done"]         # Priya's report is not Ravi's step
    assert TestClient(server.app).get("/api/v2/me/setup", headers=H).status_code == 401


def test_setup_needs_the_app_header():
    c = person("Hari")
    assert c.put("/api/v2/me/setup", json={"dismiss": True}, headers={"x-tht": ""}).status_code in (400, 403)


# ---- 2. Today: urgent items, and visits / tokens that follow person privacy -------------------------------------------
def test_today_alerts_show_an_open_family_sos_and_a_nearby_request_for_a_donor():
    import time
    from api.db import session
    from api.models import BloodRequest, Donor, SosAlert, Store
    pr, ra, amma = family()
    h = pr.get("/api/v2/me").json()["household"]
    with session() as db:
        db.add(SosAlert(household_id=h, token=uuid.uuid4().hex, member_id=amma, name="Amma", data={}, active=True, lat=13.0, lng=80.2))
        db.add(SosAlert(household_id=h, token=uuid.uuid4().hex, member_id=amma, name="Old", data={}, active=False))
        db.add(Donor(household_id=h, member_id=pr.pid, name="Priya", group="O+", lat=13.0, lng=80.25, radius_km=15))
        s = Store(kind="bloodbank", name="City Blood Bank", city="Chennai", lat=13.01, lng=80.25, verified=True, active=True)
        db.add(s)
        db.flush()
        db.add(BloodRequest(store_id=s.id, group="A+", hospital="Near Hospital", lat=13.01, lng=80.25, urgency="now", expires=int(time.time()) + 3600))
        db.add(BloodRequest(store_id=s.id, group="A+", hospital="Far Hospital", lat=17.4, lng=78.4, urgency="now", expires=int(time.time()) + 3600))
        db.add(BloodRequest(store_id=s.id, group="O-", hospital="Wrong Group", lat=13.01, lng=80.25, urgency="now", expires=int(time.time()) + 3600))
    a = pr.get("/api/v2/today/alerts").json()
    assert [x["name"] for x in a["sos"]] == ["Amma"] and a["sos"][0]["url"].startswith("/sos/")
    assert [x["hospital"] for x in a["blood"]] == ["Near Hospital"]          # within the radius, and O+ can give to A+
    b = ra.get("/api/v2/today/alerts").json()
    assert [x["name"] for x in b["sos"]] == ["Amma"] and b["blood"] == []   # Priya's donor profile is hers alone
    other = person("Stranger")
    assert other.get("/api/v2/today/alerts").json()["sos"] == []             # another family sees nothing


def test_visits_and_tokens_follow_person_privacy():
    from api.db import session
    from api.models import Appointment, Store, Token
    pr, ra, amma = family()
    h = pr.get("/api/v2/me").json()["household"]
    with session() as db:
        s = Store(kind="hospital", name="Kauvery", city="Chennai", lat=13.0, lng=80.2, verified=True, active=True)
        db.add(s)
        db.flush()
        db.add(Appointment(household_id=h, member_id=ra.pid, member_name="Ravi", store_id=s.id, date="2026-12-20", doctor="Dr Private", status="confirmed"))
        db.add(Appointment(household_id=h, member_id=amma, member_name="Amma", store_id=s.id, date="2026-12-20", doctor="Dr Amma", status="confirmed"))
        from api.queue import today
        db.add(Token(store_id=s.id, doctor_id="d", household_id=h, member_id=ra.pid, member="Ravi", day=today(), number=7, state="waiting"))
    K = {"X-DoKKo-Key": pr.key}
    docs = [a["doctor"] for a in pr.get("/api/v1/appointments", headers=K).json()["appointments"]]
    assert "Dr Amma" in docs and "Dr Private" not in docs                    # Ravi shares nothing with Priya
    docs = [a["doctor"] for a in ra.get("/api/v1/appointments", headers=K).json()["appointments"]]
    assert "Dr Private" in docs
    assert "Dr Private" not in str(pr.get("/api/v1/inbox", headers=K).json()["appointments"])
    assert pr.get("/api/v1/queue", headers=K).json()["tokens"] == []
    t = ra.get("/api/v1/queue", headers=K).json()["tokens"]
    assert t and t[0]["number"] == 7 and t[0]["memberId"] == ra.pid


def test_orders_carry_the_person_they_are_for():
    from api.routes import order_json
    from api.models import Order
    import time
    o = Order(id="OX1", household_id="h", store_id="s", kind="lab", items=[], member="Amma", member_id="p_amma", status="placed", timeline=[], created=int(time.time()))
    assert order_json(o)["memberId"] == "p_amma"


def test_today_feed_respects_access_in_the_app():
    f = _fn("tdItems")
    assert "if(can(p,'all')){const plan=dosePlan(p.id)" in f                 # doses only for those who may see medicines
    assert "writer(q)&&REC[q.id]" in f and "if(writer(p)&&!isKid(p))" in f
    assert "o.memberId?o.memberId===p.id:p.self" in f and "a.member===p.id||(!a.member&&p.self)" in f
    feed = _fn("tdFeed")
    assert "can(p,'summary')" in feed and "Nothing needs" in feed
    assert "+tdFeed(p,{empty:1})+" in _fn("gbHome")


# ---- 3. trends and the doctor summary -------------------------------------------------------------------------------
def _report(c, pid, day, vals):
    META = {"hba1c": ("HbA1c", "%", "4.0 - 5.6"), "ldl": ("LDL Cholesterol", "mg/dL", "0 - 100"), "tsh": ("TSH", "µIU/mL", "0.4 - 4.5"), "na": ("Sodium", "mmol/L", "135 - 145")}
    f = [{"test": META[k][0], "code": k, "value": v, "unit": META[k][1], "ref": META[k][2], "flag": "high" if k != "na" and float(v) > float(META[k][2].split(" - ")[1]) else "normal"} for k, v in vals.items()]
    r = c.post(f"/api/v2/people/{pid}/records", json={"kind": "report", "day": day, "data": {"title": "Checkup", "lab": "Apollo", "findings": f}})
    assert r.status_code == 200, r.text


def test_doctor_summary_has_key_results_with_arrows_medicines_and_visits():
    c = person("Anita")
    _report(c, c.pid, "2026-01-10", {"hba1c": "7.9", "ldl": "148", "tsh": "3.1", "na": "139"})
    _report(c, c.pid, "2026-10-10", {"hba1c": "6.6", "ldl": "160", "tsh": "3.1", "na": "140"})
    c.post(f"/api/v2/people/{c.pid}/records", json={"kind": "med", "data": {"name": "Metformin 500 mg", "dose": "1 tablet", "times": ["08:00"], "note": "After food"}})
    c.post(f"/api/v2/people/{c.pid}/records", json={"kind": "visitnote", "day": "2026-10-12", "data": {"doctor": "Dr Iyer", "note": "Keep walking", "follow": "2027-01-12"}})
    h = c.get(f"/api/v2/people/{c.pid}/summary?months=24").text
    assert "Key results" in h and "Penicillin" in h and "Type 2 diabetes" in h
    kr = h[h.index("Key results"):h.index("Current medicines")]
    assert kr.index("HbA1c") < kr.index("LDL") < kr.index("TSH")              # in the order a doctor reads them
    assert "Lower than last time" in kr and "Higher than last time" in kr and "Same as last time" in kr
    assert "<svg class=sp" in kr and "Sodium" not in kr                       # small lines for key tests; others below
    assert "Other results" in h and "Sodium" in h[h.index("Other results"):]
    assert "Recent visits" in h and "Dr Iyer" in h and "Metformin 500 mg" in h
    assert "@media print" in h and "<script" not in h
    p = c.get(f"/api/v2/people/{c.pid}/summary?months=24&print=1").text
    assert "setTimeout(()=>print()" in p


def test_doctor_link_is_private_expiring_and_hides_what_was_not_shared():
    c = person("Kala")
    _report(c, c.pid, "2026-10-10", {"hba1c": "6.6"})
    c.post(f"/api/v2/people/{c.pid}/records", json={"kind": "med", "data": {"name": "Atorvastatin 10 mg", "times": ["21:00"]}})
    c.post(f"/api/v2/people/{c.pid}/records", json={"kind": "visitnote", "day": "2026-10-12", "data": {"doctor": "Dr Secret", "note": "x"}})
    r = c.post(f"/api/v2/people/{c.pid}/doctor-share", json={"hours": 24, "meds": False}).json()
    page = TestClient(server.app).get("/dr/" + r["url"].rsplit("/", 1)[1])
    assert page.status_code == 200 and "noindex" in page.headers.get("x-robots-tag", "")
    assert "HbA1c" in page.text and "Atorvastatin" not in page.text and "Dr Secret" not in page.text
    assert c.delete(f"/api/v2/doctor-shares/{r['token']}").status_code == 200
    assert TestClient(server.app).get("/dr/" + r["url"].rsplit("/", 1)[1]).status_code == 404


def test_trend_page_links_every_point_to_its_report_and_uses_no_chart_library():
    t = _fn("openTrend")
    assert "trOpen('${pid}','${q.rid}')" in t and 'role="button"' in t and "Lab range" in t
    assert "<svg" in t and "chart.js" not in UH.lower() and "cdn.jsdelivr" not in UH
    assert "trendsStrip(p)+recordsBody(p)" in UH
    d = _fn("openDocSummary")
    assert "summary?months=12&print=1" in d and "dsShare(" in d and "writer(p)" in d


# ---- 4. ordering ------------------------------------------------------------------------------------------------------
def test_slots_cover_three_days_and_fasting_keeps_to_mornings():
    from api.routes import _slots
    allx, fast = _slots(False), _slots(True)
    assert len(allx) > 10 and len(allx) <= 21
    assert not any(re.search(r"\b(4|5):00 PM", x) for x in fast)
    c = person("Slots")
    from api.db import session
    from api.models import Store
    with session() as db:
        s = Store(kind="lab", name="Slot Lab", city="Chennai", lat=13.0, lng=80.2, home_collection=True, verified=True, active=True)
        db.add(s)
        db.flush()
        sid = s.id
    rows = c.get(f"/api/v2/stores/{sid}/slots?fasting=1").json()["rows"]
    assert rows and all("PM" not in x["slot"] for x in rows) and all(x["left"] > 0 for x in rows)


def test_lab_tests_say_what_is_included():
    t = TestClient(server.app).get("/api/v1/labs/tests", headers=H).json()["tests"]
    cbc = next(x for x in t if x["code"] == "cbc")
    assert cbc["typical"] > 0 and cbc["values"] >= 1 and cbc["sample"]


def test_ordering_pages_have_steps_a_slot_grid_and_a_sticky_total():
    lp = _fn("labPick")
    assert "ckSteps('lab',2)" in lp and "slotBind(l," in lp and 'class="lbar glass ckb"' in lp and 'id="lbook"' in lp
    assert "addrMount('addrbox','lab',l.id)" in lp and "payPick('lpay'" in lp and "memberId:p.id" in lp
    assert "FX.jb=o.id" in lp and "openOrder(o.id)" in lp
    g = UH[UH.index("function slotGrid("):UH.index("function slotBind(")]
    assert "disabled" in g and "'Full'" in g
    rp = _fn("rxPick")
    assert "ckSteps('med',2)" in rp and 'id="rbook"' in rp and "rxShared:!!RXO.rx" in rp
    assert "ckSteps('lab',0)" in _fn("labPage") and "ckSteps('med',0)" in _fn("openPharmacy")
    assert "await fxLoc()" in _fn("labNear") and "await fxLoc()" in _fn("rxNear")   # prices near the visit address, not "no lab near you"


def test_new_strings_have_tamil_telugu_and_hindi():
    root = Path(__file__).resolve().parents[1] / "web" / "i18n"
    for lang in ("ta", "te", "hi"):
        s = (root / f"{lang}.js").read_text(encoding="utf-8")
        for k in ("Who is in your family?", "Add your first lab report", "Nothing needs you right now", "Doctor summary", "Choose a time", "Skip this step"):
            assert f'"{k}"' in s, (lang, k)
