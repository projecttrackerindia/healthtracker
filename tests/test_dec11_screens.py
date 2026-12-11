"""11 Dec 2026: the backend pieces behind the new screens, and the classic app's endpoints retired in production.

* pharmacy: cancel a counter bill with a reason (the reason reaches the activity log)
* lab: set, check and reset a reference range
* hospital desk: the owner's "Desk PINs" list
* family app: watch and phone readings become vitals once, through /api/v2/wear
* production answers 410 for endpoints only the classic app called

Run: python -m pytest -q tests/test_dec11_screens.py
"""
import os
import time
import uuid
from datetime import date

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_dec11_screens.db"

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
from api.db import Base, engine, session  # noqa: E402
from api.models import CatalogMed, DeviceLink, LabTest, PartnerUser, Store  # noqa: E402
from api.security import hash_pw  # noqa: E402

H = {"x-tht": "1"}
PW = "Zq!8vB#2mLp@9xT"
Base.metadata.create_all(engine)


def store(kind, roles=("owner", "staff")):
    tag = uuid.uuid4().hex[:8]
    with session() as db:
        s = Store(kind=kind, name=f"Test {kind} {tag}", city="Chennai", lat=13.0, lng=80.2, active=True, verified=True)
        db.add(s)
        db.flush()
        for role in roles:
            db.add(PartnerUser(store_id=s.id, email=f"{role}{tag}@t.test", name=role.title(), role=role,
                               pw_hash=hash_pw(PW), active=True, must_change=False))
        if kind == "pharmacy" and not db.get(CatalogMed, f"dolo{tag}"):
            db.add(CatalogMed(sku=f"dolo{tag}", name="Dolo 650 " + tag, schedule="", rx=False, mrp=30))
        if kind == "lab":
            db.add(LabTest(store_id=s.id, code="hba1c", name="HbA1c", price=550))
        return s.id, tag


def partner(email):
    c = TestClient(server.app)
    assert c.post("/api/partner/login", json={"email": email, "password": PW}, headers=H).status_code == 200
    return c


def family(name="Lakshmi"):
    c = TestClient(server.app)
    c.__enter__()
    c.headers.update(H)
    u = uuid.uuid4().hex[:8]
    r = c.post("/api/v1/auth/signup/start", json={"name": name, "email": f"{u}@example.com", "phone": "9" + str(uuid.uuid4().int)[-9:].zfill(9), "password": PW, "terms": True})
    r = c.post("/api/v1/auth/signup/verify", json={"flow": r.json()["flow"], "code": r.json()["demo"]})
    assert r.status_code == 200, r.text
    c.pid = c.post("/api/v2/people", json={"name": name, "profile": {"dob": "1970-05-01", "sex": "female"}}).json()["id"]
    return c


# ------------------------------------------------------------------------------------------------ pharmacy
def test_cancel_a_counter_bill_with_a_reason():
    sid, tag = store("pharmacy")
    o = partner(f"owner{tag}@t.test")
    o.post("/api/partner/desk/purchases", headers=H, json={"supplier": "Lakshmi Distributors", "invoiceNo": "LD/1", "date": date.today().isoformat(),
                                                          "dueDays": 30, "returnDays": 30, "add": True,
                                                          "lines": [{"sku": f"dolo{tag}", "name": "Dolo 650", "batch": "D1", "exp": "08/2027", "qty": 20, "rate": 20, "mrp": 30, "gst": 12}]})
    b = o.post("/api/partner/desk/bills", headers=H, json={"lines": [{"sku": f"dolo{tag}", "qty": 2}], "pay": "cash"}).json()["bill"]
    r = o.post(f"/api/partner/desk/bills/{b['id']}/cancel", headers=H, json={"reason": "Wrong strength"})
    assert r.status_code == 200 and r.json()["bill"]["cancelled"] is True
    day = o.get("/api/partner/desk/bills", headers=H).json()
    assert day["count"] == 0 and day["bills"][0]["cancelled"] is True          # stays in the list, marked
    ev = o.get("/api/partner/activity?kind=cancel", headers=H).json()["events"]
    assert ev and "Wrong strength" in ev[0]["text"]
    # an older caller with no body still works
    b2 = o.post("/api/partner/desk/bills", headers=H, json={"lines": [{"sku": f"dolo{tag}", "qty": 1}], "pay": "cash"}).json()["bill"]
    assert o.post(f"/api/partner/desk/bills/{b2['id']}/cancel", headers=H).status_code == 200


# ------------------------------------------------------------------------------------------------ lab
def test_lab_sets_checks_and_resets_a_range():
    sid, tag = store("lab")
    o, st = partner(f"owner{tag}@t.test"), partner(f"staff{tag}@t.test")
    rg = lambda c: {x["analyte"]: x for x in c.get("/api/partner/lab/catalog", headers=H).json()["ranges"]}  # noqa: E731
    assert rg(o)["hb"]["own"] is False
    body = {"analyte": "hb", "lo": 13.5, "hi": 17.5, "loF": 12.0, "hiF": 15.5, "critLo": 7.0, "critHi": 20.0, "unit": "g/dL"}
    assert st.put("/api/partner/lab/ranges", headers=H, json=body).status_code == 403           # staff do not set ranges
    r = o.put("/api/partner/lab/ranges", headers=H, json=body)
    assert r.status_code == 200 and r.json()["range"]["own"] is True and r.json()["range"]["lo"] == 13.5
    for bad in ({**body, "lo": 18}, {**body, "critLo": 13}, {**body, "critHi": 16}, {**body, "lo": None, "hi": None}, {**body, "loF": -1}):
        assert o.put("/api/partner/lab/ranges", headers=H, json=bad).status_code == 400, bad
    assert o.put("/api/partner/lab/ranges", headers=H, json={**body, "analyte": "nope"}).status_code == 400
    r = o.delete("/api/partner/lab/ranges/hb", headers=H)
    assert r.status_code == 200 and r.json()["range"]["own"] is False and r.json()["range"]["lo"] == 13.0
    assert st.delete("/api/partner/lab/ranges/hb", headers=H).status_code == 403


# ------------------------------------------------------------------------------------------------ hospital desk
def test_owner_sees_desk_pins():
    sid, tag = store("hospital", roles=("owner", "staff", "doctor"))
    o, st = partner(f"owner{tag}@t.test"), partner(f"staff{tag}@t.test")
    assert st.put("/api/partner/hos/pin", headers=H, json={"pin": "482913", "password": PW}).status_code == 200
    j = o.get("/api/partner/hos/staff", headers=H).json()["staff"]
    by = {x["role"]: x for x in j}
    assert by["staff"]["hasPin"] is True and by["doctor"]["hasPin"] is False and by["staff"]["locked"] is False
    assert st.get("/api/partner/hos/staff", headers=H).status_code == 403


# ------------------------------------------------------------------------------------------------ watches and phones
def _ms(days_ago, hour=9):
    return int((time.time() - days_ago * 86400) // 86400 * 86400 * 1000 + hour * 3600 * 1000)


def test_phone_readings_become_vitals_once():
    c = family()
    data = {"heartRate": [{"t": _ms(2), "bpm": 62, "resting": True}, {"t": _ms(3), "bpm": 70}, {"t": _ms(3, 12), "bpm": 90}, {"t": _ms(3, 15), "bpm": 80}],
            "bloodPressure": [{"t": _ms(2), "sys": 132, "dia": 86, "id": "bp1"}, {"t": _ms(2), "sys": 70, "dia": 90}],
            "spo2": [{"t": _ms(2), "pct": 97}, {"t": _ms(2, 10), "pct": 95}],
            "steps": [{"date": "2026-12-09", "count": 6400}]}
    r = c.post("/api/v2/wear/import", json={"person": c.pid, "src": "hc", "days": 30, "data": data})
    assert r.status_code == 200, r.text
    assert r.json()["added"] == 4 and r.json()["notKept"] == ["steps"]                # rest HR, median HR, one BP, SpO2 average
    vit = c.get(f"/api/v2/people/{c.pid}/records?kind=vital").json()
    assert sorted(v.get("hr", 0) for v in vit if "hr" in v) == [62, 80] and any(v.get("bp") == "132/86" for v in vit)
    assert all(v["src"] == "Health Connect" for v in vit)
    assert c.post("/api/v2/wear/import", json={"person": c.pid, "src": "hc", "data": data}).json()["added"] == 0   # twice adds nothing twice
    # someone else cannot write into this person
    other = family("Ravi")
    assert other.post("/api/v2/wear/import", json={"person": c.pid, "src": "hc", "data": data}).status_code in (403, 404)


def test_watch_accounts_status_and_unlink():
    c = family()
    st = c.get(f"/api/v2/wear/status?person={c.pid}").json()
    assert {p["id"] for p in st["providers"]} == {"withings", "oura"} and st["closed"][0]["id"] == "fitbit" and st["canChange"] is True
    assert c.post("/api/v2/wear/withings/start", json={"person": c.pid}).status_code == 503      # no developer keys in tests
    with session() as db:
        from api.models import Person
        hh = db.get(Person, c.pid).household_id
        db.add(DeviceLink(household_id=hh, member_id=c.pid, provider="oura", blob=b"x"))
    assert next(p for p in c.get(f"/api/v2/wear/status?person={c.pid}").json()["providers"] if p["id"] == "oura")["linked"] is True
    assert c.delete(f"/api/v2/wear/oura?person={c.pid}").status_code == 200
    assert c.delete(f"/api/v2/wear/oura?person={c.pid}").status_code == 404


# ------------------------------------------------------------------------------------------------ the classic app
def test_classic_endpoints_are_gone_in_production(monkeypatch):
    c = TestClient(server.app)
    monkeypatch.setenv("RETIRE_CLASSIC", "1")
    for method, path in (("GET", "/api/v1/sync"), ("PUT", "/api/v1/sync"), ("DELETE", "/api/v1/sync"), ("GET", "/api/v1/fitbit/status"),
                         ("POST", "/api/v1/wear/oura/sync"), ("GET", "/api/v1/files"), ("POST", "/api/v1/ai/insight")):
        assert c.request(method, path, headers=H).status_code == 410, (method, path)
    # what the signed-in app still uses is untouched
    assert c.get("/api/v1/wear/oura/callback", headers=H, follow_redirects=False).status_code != 410
    assert c.get("/api/v1/i18n", headers=H).status_code != 410
    monkeypatch.setenv("RETIRE_CLASSIC", "0")
    assert c.get("/api/v1/sync", headers=H).status_code != 410
    monkeypatch.delenv("RETIRE_CLASSIC")
    monkeypatch.setenv("APP_ENV", "production")
    assert server.retire_classic() is True
    monkeypatch.setenv("APP_ENV", "test")
    assert server.retire_classic() is False
