"""Urban Health (11 Dec 2026): post-quantum sealing and signatures, AI off switches at four levels, and the shared
hospital desk with staff PINs.

Run: python -m pytest -q tests/test_hospital_desk.py
"""
import os
import uuid
from datetime import date

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_hospital_desk.db"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
from api import aiswitch, family, pqc, storage  # noqa: E402
from api.db import Base, engine, session  # noqa: E402
from api.models import Appointment, Household, PartnerUser, Store  # noqa: E402
from api.security import hash_pw  # noqa: E402

H = {"x-tht": "1"}
PW = "Zq!8vB#2mLp@9xT"
Base.metadata.create_all(engine)


# ------------------------------------------------------------------------------------------------ post-quantum
def test_seal_round_trip_and_tamper():
    blob = pqc.seal(b"family health record", b"aad")
    assert blob[:2] == b"q1" and len(blob) > 1100
    assert pqc.open_(blob, b"aad") == b"family health record"
    with pytest.raises(Exception):
        pqc.open_(blob, b"other aad")
    bad = bytearray(blob)
    bad[40] ^= 1                                  # inside the ML-KEM ciphertext
    with pytest.raises(Exception):
        pqc.open_(bytes(bad), b"aad")
    assert pqc.seal(b"x", b"a") != pqc.seal(b"x", b"a")   # fresh key and nonce every time


def test_q1_is_read_by_default_and_written_only_when_switched_on(monkeypatch):
    # Default: the older formats are written, so a rollback to a build that cannot read q1 never meets one.
    monkeypatch.delenv("PQC_AT_REST", raising=False)
    old, oldf = family.encrypt({"old": True}), storage.seal(b"%PDF-1.4 old")
    assert old[:2] == b"v1" and family.decrypt(old) == {"old": True}
    assert oldf[:2] == b"f1" and storage.unseal(oldf) == b"%PDF-1.4 old"
    # Switched on (once no rollback past this build is possible): q1 written, and everything still reads.
    monkeypatch.setenv("PQC_AT_REST", "1")
    b = family.encrypt({"name": "Ravi", "bp": "138/86"})
    assert b[:2] == b"q1" and family.decrypt(b)["bp"] == "138/86"
    f = storage.seal(b"%PDF-1.4 new")
    assert f[:2] == b"q1" and storage.unseal(f) == b"%PDF-1.4 new"
    assert family.decrypt(old) == {"old": True} and storage.unseal(oldf) == b"%PDF-1.4 old"
    # and q1 written earlier still reads after it is switched off again
    monkeypatch.setenv("PQC_AT_REST", "0")
    assert family.decrypt(b)["bp"] == "138/86" and storage.unseal(f) == b"%PDF-1.4 new"


def test_hybrid_signature_needs_both_halves():
    s = pqc.sign(b"report", "lab-report")
    assert s["alg"] == "Ed25519+ML-DSA-65" and pqc.verify(b"report", s)
    assert not pqc.verify(b"reporT", s)
    assert not pqc.verify(b"report", {**s, "mldsa65": ""})
    assert not pqc.verify(b"report", {**s, "ed25519": s["ed25519"][:-4] + "AAAA"})
    assert pqc.selftest() == {"kem": True, "sig": True}


def test_public_info_endpoint():
    c = TestClient(server.app)
    j = c.get("/api/v1/pqc").json()
    assert j["kem"] == "X25519+ML-KEM-768" and j["sig"] == "Ed25519+ML-DSA-65" and len(j["kid"]) == 16


# ------------------------------------------------------------------------------------------------ fixtures
def hospital(n_docs=2):
    tag = uuid.uuid4().hex[:8]
    with session() as db:
        s = Store(kind="hospital", name=f"Lotus {tag}", city="Chennai", lat=13.0, lng=80.2, active=True, verified=True, phone="04424400000")
        db.add(s)
        db.flush()
        own = PartnerUser(store_id=s.id, email=f"own{tag}@h.test", name="Rajesh V.", role="owner", pw_hash=hash_pw(PW), active=True, must_change=False)
        desk = PartnerUser(store_id=s.id, email=f"desk{tag}@h.test", name="Priya S.", role="staff", pw_hash=hash_pw(PW), active=True, must_change=False)
        docs = [PartnerUser(store_id=s.id, email=f"doc{i}{tag}@h.test", name=f"Dr. Meena {i}", role="doctor", reg_no=f"TN-{i}", verified=True,
                            pw_hash=hash_pw(PW), active=True, must_change=False, specialty="Cardiology") for i in range(n_docs)]
        h = Household(key=uuid.uuid4().hex, name="Kumar family", city="Chennai")
        db.add_all([own, desk, h, *docs])
        db.flush()
        return {"sid": s.id, "tag": tag, "own": own.id, "desk": desk.id, "docs": [d.id for d in docs], "hh": h.id}


def login(email):
    c = TestClient(server.app)
    assert c.post("/api/partner/login", json={"email": email, "password": PW}, headers=H).status_code == 200
    return c


# ------------------------------------------------------------------------------------------------ AI switches
def test_ai_switch_levels_block_in_order(monkeypatch):
    x = hospital(1)
    own = login(f"own{x['tag']}@h.test")
    calls = []
    monkeypatch.setattr("api.ai.provider_order", lambda: ["fake"])
    monkeypatch.setattr("api.ai._anthropic_create", lambda **kw: calls.append(1) or type("R", (), {"usage": None})())
    who = {"store": x["sid"], "role": "doctor", "person": "p:" + x["docs"][0]}
    assert aiswitch.blocked("consult", who) is None
    # organisation, one feature
    r = own.put("/api/partner/ai", headers=H, json={"on": False, "feature": "consult", "reason": "audit"})
    assert r.status_code == 200 and r.json()["org"]["features"]["consult"] is False
    aiswitch.forget()
    assert aiswitch.blocked("consult", who) == "org" and aiswitch.blocked("ask", who) is None
    own.put("/api/partner/ai", headers=H, json={"on": True, "feature": "consult"})
    # role
    own.put("/api/partner/ai/role", headers=H, json={"on": False, "role": "doctor"})
    aiswitch.forget()
    assert aiswitch.blocked("consult", who) == "role" and aiswitch.blocked("consult", {**who, "role": "staff"}) is None
    own.put("/api/partner/ai/role", headers=H, json={"on": True, "role": "doctor"})
    # person, by the doctor themself
    doc = login(f"doc0{x['tag']}@h.test")
    assert doc.put("/api/partner/ai", headers=H, json={"on": False}).status_code == 403     # not the owner
    assert doc.put("/api/partner/ai/person", headers=H, json={"on": False, "person": x["docs"][0]}).status_code == 200
    aiswitch.forget()
    assert aiswitch.blocked("ask", who) == "person"
    # the history is signed
    log = own.get("/api/partner/ai", headers=H).json()["log"]
    assert log and all(r["signed"] for r in log)
    doc.put("/api/partner/ai/person", headers=H, json={"on": True, "person": x["docs"][0]})
    aiswitch.forget()


def test_ai_create_refuses_when_platform_is_off(monkeypatch):
    monkeypatch.setattr("api.ai.provider_order", lambda: ["anthropic"])
    hit = []
    monkeypatch.setattr("api.ai._anthropic_create", lambda **kw: hit.append(1))
    with session() as db:
        aiswitch.set_switch(db, "platform", "", "*", False, "test")
        db.commit()
    try:
        from api import ai
        with pytest.raises(aiswitch.AiOff) as e:
            ai.create(max_tokens=5, messages=[{"role": "user", "content": "hi"}])
        assert "Urban Health has switched AI off" in str(e.value) and not hit
    finally:
        with session() as db:
            aiswitch.set_switch(db, "platform", "", "*", True, "test")
            db.commit()


def test_feature_from_path():
    assert aiswitch.feature_for("/api/v1/ai/ask/stream") == "ask"
    assert aiswitch.feature_for("/api/v2/food/photo") == "food"
    assert aiswitch.feature_for("/api/partner/queue/tk1/visit") == "consult"
    assert aiswitch.feature_for("/api/somewhere") == "other"


# ------------------------------------------------------------------------------------------------ the desk
def test_desk_pc_pin_and_lockout():
    x = hospital(1)
    own = login(f"own{x['tag']}@h.test")
    dev = own.post("/api/partner/hos/device", headers=H, json={"name": "Front desk 1"}).json()["device"]
    # Priya sets her PIN after signing in with her password
    pr = login(f"desk{x['tag']}@h.test")
    assert pr.put("/api/partner/hos/pin", headers=H, json={"pin": "123456", "password": PW}).status_code == 400   # weak
    assert pr.put("/api/partner/hos/pin", headers=H, json={"pin": "482913", "password": "wrong"}).status_code == 401
    assert pr.put("/api/partner/hos/pin", headers=H, json={"pin": "482913", "password": PW}).status_code == 200
    pc = TestClient(server.app)
    assert pc.get("/api/partner/hos/device", headers=H).status_code == 401           # not an approved PC
    info = pc.get("/api/partner/hos/device", headers={**H, "x-desk-device": dev}).json()
    assert info["pc"] == "Front desk 1" and [s["name"] for s in info["staff"]] == ["Priya S."]
    hd = {**H, "x-desk-device": dev}
    r = pc.post("/api/partner/hos/pin", headers=hd, json={"staff": x["desk"], "pin": "000001"})
    assert r.status_code == 401 and "4 tries left" in r.json()["detail"]
    assert pc.post("/api/partner/hos/pin", headers=hd, json={"staff": x["desk"], "pin": "482913"}).status_code == 200
    assert pc.get("/api/partner/hos/today", headers=hd).status_code == 200
    # PIN without an approved PC: refused
    assert TestClient(server.app).post("/api/partner/hos/pin", headers=H, json={"staff": x["desk"], "pin": "482913"}).status_code == 401
    for _ in range(5):
        r = pc.post("/api/partner/hos/pin", headers=hd, json={"staff": x["desk"], "pin": "999998"})
    assert r.status_code == 423
    assert pc.post("/api/partner/hos/pin", headers=hd, json={"staff": x["desk"], "pin": "482913"}).status_code == 423
    # the owner clears it; it has to be set again
    assert own.post(f"/api/partner/hos/staff/{x['desk']}/pin-reset", headers=H).status_code == 200
    assert pc.get("/api/partner/hos/device", headers=hd).json()["staff"] == []


def test_desk_pin_session_is_desk_only_and_tied_to_its_pc():
    x = hospital(1)
    own = login(f"own{x['tag']}@h.test")
    dev_a = own.post("/api/partner/hos/device", headers=H, json={"name": "Desk A"}).json()["device"]
    dev_b = own.post("/api/partner/hos/device", headers=H, json={"name": "Desk B"}).json()["device"]
    assert own.put("/api/partner/hos/pin", headers=H, json={"pin": "582047", "password": PW}).status_code == 200
    assert own.get("/api/partner/activity", headers=H).status_code == 200                  # password session: the portal
    pc = TestClient(server.app)
    ha, hb = {**H, "x-desk-device": dev_a}, {**H, "x-desk-device": dev_b}
    assert pc.post("/api/partner/hos/pin", headers=ha, json={"staff": x["own"], "pin": "582047"}).status_code == 200
    assert pc.get("/api/partner/hos/today", headers=ha).status_code == 200
    assert pc.get("/api/partner/me", headers=ha).status_code == 200
    # the desk's PIN session is not a portal session
    assert pc.get("/api/partner/activity", headers=ha).status_code == 401
    # nor does it work without its PC, or on another approved PC
    assert pc.get("/api/partner/hos/today", headers=H).status_code == 401
    assert pc.get("/api/partner/hos/today", headers=hb).status_code == 401
    # a PIN cannot approve more PCs or clear someone's PIN; that needs the password
    assert pc.post("/api/partner/hos/device", headers=ha, json={"name": "Sneaky"}).status_code == 403
    assert pc.post(f"/api/partner/hos/staff/{x['desk']}/pin-reset", headers=ha).status_code == 403
    assert len(own.get("/api/partner/hos/devices", headers=H).json()["devices"]) == 2


def test_removing_a_desk_pc_ends_it_at_once():
    x = hospital(1)
    own = login(f"own{x['tag']}@h.test")
    dev = own.post("/api/partner/hos/device", headers=H, json={"name": "Old desk"}).json()["device"]
    pr = login(f"desk{x['tag']}@h.test")
    assert pr.put("/api/partner/hos/pin", headers=H, json={"pin": "482913", "password": PW}).status_code == 200
    pc = TestClient(server.app)
    hd = {**H, "x-desk-device": dev}
    assert pc.post("/api/partner/hos/pin", headers=hd, json={"staff": x["desk"], "pin": "482913"}).status_code == 200
    lst = own.get("/api/partner/hos/devices", headers=H).json()["devices"]
    assert [d["name"] for d in lst] == ["Old desk"] and lst[0]["lastUser"] == "Priya S." and lst[0]["lastSeen"]
    # staff cannot list or remove PCs
    assert pr.get("/api/partner/hos/devices", headers=H).status_code == 403
    assert pr.delete(f"/api/partner/hos/devices/{lst[0]['id']}", headers=H).status_code == 403
    assert own.delete(f"/api/partner/hos/devices/{lst[0]['id']}", headers=H).status_code == 200
    # the signed-in PIN session, the sign-in screen and new PIN sign-ins all stop
    assert pc.get("/api/partner/hos/today", headers=hd).status_code == 401
    assert pc.get("/api/partner/hos/device", headers=hd).status_code == 401
    assert pc.post("/api/partner/hos/pin", headers=hd, json={"staff": x["desk"], "pin": "482913"}).status_code == 401
    assert own.get("/api/partner/hos/devices", headers=H).json()["devices"] == []
    assert own.delete(f"/api/partner/hos/devices/{lst[0]['id']}", headers=H).status_code == 404
    # another hospital's owner cannot remove this hospital's PCs
    y = hospital(1)
    other = login(f"own{y['tag']}@h.test")
    dev2 = own.post("/api/partner/hos/device", headers=H, json={"name": "New desk"}).json()["device"]
    did = own.get("/api/partner/hos/devices", headers=H).json()["devices"][0]["id"]
    assert other.delete(f"/api/partner/hos/devices/{did}", headers=H).status_code == 404
    assert pc.get("/api/partner/hos/device", headers={**H, "x-desk-device": dev2}).status_code == 200


def test_desk_today_checkin_and_timings():
    x = hospital(2)
    desk = login(f"desk{x['tag']}@h.test")
    d0, d1 = x["docs"]
    from datetime import datetime
    from zoneinfo import ZoneInfo
    today = datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()   # the desk's "today" is India's, not the CI box's UTC
    with session() as db:
        a = Appointment(household_id=x["hh"], member_name="Ramesh Kumar", store_id=x["sid"], date=today, time="00:01",
                        slot_date=today, slot_time="00:01", doctor="Dr. Meena 1", status="confirmed", why="BP review")
        db.add(a)
        db.flush()
        aid = a.id
    desk.post("/api/partner/queue/add", headers=H, json={"store": x["sid"], "doctor": d0, "member": "Walk In", "why": "Fever"})
    t = desk.get("/api/partner/hos/today", headers=H).json()
    assert t["kpi"]["waiting"] == 1 and t["kpi"]["booked"] == 1 and t["kpi"]["notArrived"] == 1
    assert t["arrivals"][0]["name"] == "Ramesh Kumar" and any(n["kind"] == "late" for n in t["needs"])
    tok = desk.post(f"/api/partner/hos/appointments/{aid}/checkin", headers=H, json={}).json()
    assert tok["number"] == 1 and tok["doctorId"] == d1 and tok["kind"] == "appointment"
    again = desk.post(f"/api/partner/hos/appointments/{aid}/checkin", headers=H, json={}).json()
    assert again["id"] == tok["id"]                                                    # once
    t = desk.get("/api/partner/hos/today", headers=H).json()
    assert t["kpi"]["arrived"] == 1 and t["arrivals"] == []
    # timings: the desk can read, only the owner or the doctor can change
    assert desk.put(f"/api/partner/hos/timings/{d0}", headers=H, json={"room": "204", "week": {"mon": [["09:00", "13:00"]]}}).status_code == 403
    own = login(f"own{x['tag']}@h.test")
    bad = own.put(f"/api/partner/hos/timings/{d0}", headers=H, json={"week": {"mon": [["09:00", "13:00"], ["12:00", "15:00"]]}})
    assert bad.status_code == 400
    ok = own.put(f"/api/partner/hos/timings/{d0}", headers=H, json={"room": "204", "week": {"mon": [["09:00", "13:00"], ["17:00", "20:00"]]}, "leave": [today]})
    assert ok.status_code == 200
    d = next(d for d in desk.get("/api/partner/hos/today", headers=H).json()["doctors"] if d["id"] == d0)
    assert d["room"] == "204" and d["leave"] is True


def test_desk_page_served():
    c = TestClient(server.app)
    r = c.get("/desk")
    assert r.status_code == 200 and "Hospital desk" in r.text and r.headers["cache-control"] == "no-cache"
