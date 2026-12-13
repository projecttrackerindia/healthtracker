"""The lab desk: walk-ins, labels, results against the lab's ranges, critical values, Westgard QC, signing.

Run: python -m pytest -q tests/test_labdesk.py
"""
import os
import uuid

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_labdesk.db"

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
from api.db import Base, engine, session  # noqa: E402
from api.labdesk import westgard  # noqa: E402
from api.models import Household, LabTest, Order, PartnerUser, Store  # noqa: E402
from api.security import hash_pw  # noqa: E402

H = {"x-tht": "1"}
PW = "Zq!8vB#2mLp@9xT"
Base.metadata.create_all(engine)


def lab():
    tag = uuid.uuid4().hex[:8]
    with session() as db:
        s = Store(kind="lab", name=f"Nila {tag}", city="Chennai", lat=13.0, lng=80.2, active=True, verified=True)
        db.add(s)
        db.flush()
        for role in ("owner", "staff"):
            db.add(PartnerUser(store_id=s.id, email=f"{role}{tag}@l.test", name=role.title(), role=role,
                               pw_hash=hash_pw(PW), active=True, must_change=False))
        for code, name, price in (("hba1c", "HbA1c", 550), ("glu_f", "Fasting glucose", 120), ("lipid", "Lipid profile", 700), ("kft", "Kidney function", 650)):
            db.add(LabTest(store_id=s.id, code=code, name=name, price=price))
        h = Household(key=uuid.uuid4().hex, name="Ravi's family", city="Chennai")
        db.add(h)
        db.flush()
        o = Order(household_id=h.id, store_id=s.id, kind="lab", status="collected", items=[{"code": "kft", "name": "Kidney function"}], total=650)
        db.add(o)
        db.flush()
        return s.id, tag, o.id


def client(email):
    c = TestClient(server.app)
    assert c.post("/api/partner/login", json={"email": email, "password": PW}, headers=H).status_code == 200
    return c


def test_westgard_rules():
    assert westgard([98, 99, 97, 98.5], 98, 2.5) == ""
    assert westgard([98, 98, 104], 98, 2.5) == "1-2s"
    assert westgard([98, 106], 98, 2.5) == "1-3s"
    assert westgard([103.5, 104], 98, 2.5) == "2-2s"
    assert westgard([92.5, 103.5], 98, 2.5) == "R-4s"
    assert westgard([101, 101, 101, 101], 98, 2.5) == "4-1s"


def test_walkin_labels_flags_and_history():
    sid, tag, _ = lab()
    c = client(f"staff{tag}@l.test")
    r = c.post("/api/partner/lab/visits", headers=H, json={"name": "Ravi Kumar", "age": 52, "sex": "M", "phone": "9444018123",
                                                            "referred": "Dr. S. Anand", "tests": ["hba1c", "glu_f", "lipid"], "pay": "upi"})
    assert r.status_code == 200, r.text
    v = r.json()["visit"]
    assert v["total"] == 1370 and {l["tube"] for l in v["labels"]} == {"EDTA", "FLU", "SST"}
    r = c.put(f"/api/partner/lab/visits/{v['id']}/results", headers=H, json={"values": {"hba1c": 7.1, "glu_f": 131, "tc": 186, "ldl": 118, "hdl": 44, "tg": 172}})
    rows = {x["analyte"]: x for x in r.json()["visit"]["rows"]}
    assert rows["hba1c"]["flag"] == "high" and rows["hdl"]["flag"] == "ok" and rows["ldl"]["ref"] == "Below 100"
    assert r.json()["visit"]["status"] == "resulted"
    # staff can't sign
    assert c.post(f"/api/partner/lab/visits/{v['id']}/sign", headers=H).status_code == 403
    o = client(f"owner{tag}@l.test")
    s = o.post(f"/api/partner/lab/visits/{v['id']}/sign", headers=H)
    assert s.status_code == 200 and s.json()["visit"]["status"] == "signed"
    assert o.get(f"/api/partner/lab/visits/{v['id']}/report.pdf", headers=H).content[:4] == b"%PDF"
    p = o.post("/api/partner/lab/patient", headers=H, json={"phone": "9444018123"}).json()
    assert p["last"]["hba1c"]["v"] == 7.1 and p["patient"]["name"] == "Ravi Kumar"


def test_critical_value_must_reach_doctor_and_booking_gets_report():
    sid, tag, oid = lab()
    o = client(f"owner{tag}@l.test")
    v = o.post("/api/partner/lab/visits", headers=H, json={"name": "Ravi", "age": 52, "sex": "M", "tests": ["kft"], "orderId": oid, "pay": "app"}).json()["visit"]
    r = o.put(f"/api/partner/lab/visits/{v['id']}/results", headers=H, json={"values": {"creat": 1.6, "urea": 38, "uric": 6, "na": 139, "k": 6.8}})
    assert [x["analyte"] for x in r.json()["visit"]["critical"]] == ["k"]
    assert o.post(f"/api/partner/lab/visits/{v['id']}/sign", headers=H).status_code == 409
    o.post(f"/api/partner/lab/visits/{v['id']}/checks", headers=H, json={"sample": True, "rerun": {"k": 6.7}})
    assert "doctor" in o.post(f"/api/partner/lab/visits/{v['id']}/sign", headers=H).json()["detail"]
    o.post(f"/api/partner/lab/visits/{v['id']}/checks", headers=H, json={"called": "Dr. Anand, 11:04, will call patient"})
    s = o.post(f"/api/partner/lab/visits/{v['id']}/sign", headers=H)
    assert s.status_code == 200 and s.json()["sent"] is True
    with session() as db:
        assert db.get(Order, oid).status == "ready"


def test_failed_control_holds_results():
    sid, tag, _ = lab()
    o = client(f"owner{tag}@l.test")
    assert o.put("/api/partner/lab/qc/target", headers=H, json={"analyte": "glu_f", "level": 1, "mean": 98, "sd": 2.5, "lot": "R-1"}).status_code == 200
    assert o.post("/api/partner/lab/qc", headers=H, json={"analyte": "glu_f", "level": 1, "value": 106.5}).json()["state"] == "reject"
    v = o.post("/api/partner/lab/visits", headers=H, json={"name": "A", "tests": ["glu_f"]}).json()["visit"]
    o.put(f"/api/partner/lab/visits/{v['id']}/results", headers=H, json={"values": {"glu_f": 92}})
    assert o.post(f"/api/partner/lab/visits/{v['id']}/sign", headers=H).status_code == 409
    o.post("/api/partner/lab/qc", headers=H, json={"analyte": "glu_f", "level": 1, "value": 98.4, "action": "Reran control"})
    assert o.post(f"/api/partner/lab/visits/{v['id']}/sign", headers=H).status_code == 200
    q = o.get("/api/partner/lab/qc", headers=H).json()
    assert len(q["runs"]) == 2 and q["target"]["mean"] == 98


def test_lab_only():
    tag = uuid.uuid4().hex[:8]
    with session() as db:
        s = Store(kind="pharmacy", name=f"P {tag}", city="Chennai", lat=13.0, lng=80.2, active=True, verified=True)
        db.add(s)
        db.flush()
        db.add(PartnerUser(store_id=s.id, email=f"p{tag}@l.test", name="P", role="owner", pw_hash=hash_pw(PW), active=True, must_change=False))
    assert client(f"p{tag}@l.test").get("/api/partner/lab/visits", headers=H).status_code == 404


def test_ask_lab_waiting_and_odd():
    sid, tag, _ = lab()
    o = client(f"owner{tag}@l.test")
    v = o.post("/api/partner/lab/visits", headers=H, json={"name": "Fathima", "phone": "9840000001", "tests": ["kft"]}).json()["visit"]
    o.put(f"/api/partner/lab/visits/{v['id']}/results", headers=H, json={"values": {"creat": 0.9, "urea": 30, "uric": 5, "na": 140, "k": 4.2}})
    o.post(f"/api/partner/lab/visits/{v['id']}/sign", headers=H)
    v2 = o.post("/api/partner/lab/visits", headers=H, json={"name": "Fathima", "phone": "9840000001", "tests": ["kft"]}).json()["visit"]
    o.put(f"/api/partner/lab/visits/{v2['id']}/results", headers=H, json={"values": {"creat": 4.2}})
    a = o.post("/api/partner/ask2", headers=H, json={"q": "Any results to look at again?"}).json()
    assert a["items"] and "Creatinine 4.2" in a["items"][0]["sub"]
    assert a["action"]["kind"] == "hold" and a["action"]["visits"] == [v2["id"]]
    o.post(f"/api/partner/lab/visits/{v2['id']}/checks", headers=H, json={"hold": True})
    o.put(f"/api/partner/lab/visits/{v2['id']}/results", headers=H, json={"values": {"creat": 0.95, "urea": 30, "uric": 5, "na": 140, "k": 4.2}})
    assert o.post(f"/api/partner/lab/visits/{v2['id']}/sign", headers=H).status_code == 409
    o.post(f"/api/partner/lab/visits/{v2['id']}/checks", headers=H, json={"hold": False})
    assert o.post(f"/api/partner/lab/visits/{v2['id']}/sign", headers=H).status_code == 200
    assert any("Held" in e["text"] for e in o.get("/api/partner/activity?kind=lab", headers=H).json()["events"])
    assert "Nothing is waiting" in o.post("/api/partner/ask2", headers=H, json={"q": "which samples are still waiting"}).json()["answer"]
