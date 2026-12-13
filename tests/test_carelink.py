"""Connected care: signed prescription → family chooses pharmacy and lab → pharmacy sees the digital prescription →
lab result on those tests, if critical, reaches the doctor → the family's tracker and who can see.

Run: python -m pytest -q tests/test_carelink.py
"""
import os
import uuid
from datetime import date, timedelta

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_carelink.db"

from fastapi.testclient import TestClient  # noqa: E402

from api.fieldcrypt import email_key, phone_key  # noqa: E402
import server  # noqa: E402
from api.db import Base, engine, session  # noqa: E402
from api.models import CatalogMed, StockBatch, Household, LabTest, Order, PartnerUser, Store, StoreItem, Token, VisitRx, now  # noqa: E402
from api.security import hash_pw  # noqa: E402

H = {"x-tht": "1"}
PW = "Zq!8vB#2mLp@9xT"
Base.metadata.create_all(engine)


def world():
    tag = uuid.uuid4().hex[:8]
    with session() as db:
        c = Store(kind="hospital", name=f"Lotus {tag}", city="Chennai", lat=13.0, lng=80.2, active=True, verified=True, phone="04424400000")
        p = Store(kind="pharmacy", name=f"Sri Sai {tag}", city="Chennai", lat=13.005, lng=80.2, active=True, verified=True)
        far = Store(kind="pharmacy", name=f"Far {tag}", city="Madurai", lat=9.9, lng=78.1, active=True, verified=True)
        lb = Store(kind="lab", name=f"Nila {tag}", city="Chennai", lat=13.01, lng=80.2, active=True, verified=True, home_collection=True, collection_fee=50, phone="04424411111")
        db.add_all([c, p, far, lb])
        db.flush()
        d = PartnerUser(store_id=c.id, email=f"doc{tag}@c.test", name="S. Anand", role="doctor", reg_no="TN-1", verified=True, pw_hash=hash_pw(PW), active=True, must_change=False)
        db.add_all([d, PartnerUser(store_id=c.id, email=f"desk{tag}@c.test", name="Desk", role="owner", pw_hash=hash_pw(PW), active=True, must_change=False),
                    PartnerUser(store_id=p.id, email=f"ph{tag}@p.test", name="Revathi", role="owner", pw_hash=hash_pw(PW), active=True, must_change=False),
                    PartnerUser(store_id=lb.id, email=f"lab{tag}@l.test", name="Path", role="owner", pw_hash=hash_pw(PW), active=True, must_change=False)])
        for st in (p, far):
            for sku, n in ((f"glyco{tag}", "Glycomet 500 SR"), (f"atorva{tag}", "Atorva 10")):
                db.add(StoreItem(store_id=st.id, sku=sku + st.id[-3:], name=n, mrp=40, price=35, stock=50))
                if not db.get(CatalogMed, sku + st.id[-3:]):
                    db.add(CatalogMed(sku=sku + st.id[-3:], name=n, rx=True, mrp=40))
        db.flush()
        g = f"glyco{tag}" + p.id[-3:]
        db.add_all([StockBatch(store_id=p.id, sku=g, name="Glycomet 500 SR", batch="GM2405", exp="2027-05", qty=8, mrp=40, cost=25),
                    StockBatch(store_id=p.id, sku=g, name="Glycomet 500 SR", batch="GM2510", exp="2027-10", qty=42, mrp=40, cost=25)])
        for code, name, price in (("kft", "Kidney function", 650), ("hba1c", "HbA1c", 550)):
            db.add(LabTest(store_id=lb.id, code=code, name=name, price=price))
        h = Household(key=uuid.uuid4().hex, name="Ravi's family", city="Chennai", phone="+919444018123", lat=13.0, lng=80.2)
        db.add(h)
        db.flush()
        t = Token(store_id=c.id, doctor_id=d.id, household_id=h.id, member="Ravi Kumar", number=1, state="done", why="Sugar review")
        db.add(t)
        db.flush()
        db.add(VisitRx(token_id=t.id, store_id=c.id, household_id=h.id, doctor_id=d.id, t=now(),
                       rx={"items": [{"name": "Glycomet 500 SR", "strength": "500", "frequency": "bd", "duration": "90 days"},
                                     {"name": "Atorva 10", "frequency": "od", "duration": "90 days"},
                                     {"name": "Telma 40", "frequency": "od", "duration": "90 days"}],
                           "tests": [{"code": "kft", "name": "Kidney function", "when": "before visit"}, {"code": "hba1c", "name": "HbA1c", "when": ""}],
                           "doctor": "S. Anand", "regNo": "TN-1", "nextVisit": (date.today() + timedelta(days=20)).isoformat()}))
        return tag, h.key, t.id, p.id, lb.id, c.id


def partner(email):
    c = TestClient(server.app)
    assert c.post("/api/partner/login", json={"email": email, "password": PW}, headers=H).status_code == 200
    return c


def test_prescription_to_pharmacy_lab_and_back_to_doctor():
    tag, key, tid, pid, lid, cid = world()
    fam = TestClient(server.app)
    K = {"x-dokko-key": key}
    w = fam.get(f"/api/v1/rx/visit/{tid}/where", headers=K).json()
    assert [x["id"] for x in w["pharmacies"]] == [pid]                       # the far one is out of range
    ph = w["pharmacies"][0]
    assert ph["have"] == 2 and ph["need"] == 3
    assert {l["for"]: l["qty"] for l in ph["lines"]} == {"Glycomet 500 SR": 18, "Atorva 10": 9}
    assert w["labs"][0]["id"] == lid and w["labs"][0]["have"] == 2 and w["labs"][0]["slot"]
    assert fam.get(f"/api/v1/rx/visit/{tid}/where", headers={"x-dokko-key": uuid.uuid4().hex}).status_code in (400, 404)

    r = fam.post(f"/api/v1/rx/visit/{tid}/send", headers=K, json={"pharmacy": pid, "lab": lid, "slot": w["labs"][0]["slot"],
                                                                    "addr": {"line1": "12, 4th Cross St", "area": "Kasturba Nagar", "city": "Chennai", "pin": "600020", "lat": 13.0, "lng": 80.2}})
    assert r.status_code == 200, r.text
    po, lo = r.json()["sent"]["pharmacy"], r.json()["sent"]["lab"]

    # the pharmacy sees a digital prescription, signed, with the doctor's registration
    ph_c = partner(f"ph{tag}@p.test")
    orders = ph_c.get("/api/partner/orders", headers=H).json()
    o = next(x for x in orders["orders"] if x["id"] == po)
    assert o["erx"]["doctor"] == "S. Anand" and o["erx"]["regNo"] == "TN-1" and o["erx"]["verified"]
    assert o["rxFiles"] == [] or o["rxFiles"] == [f"erx_{tid}"]
    g = next(i for i in o["items"] if i["name"] == "Glycomet 500 SR")
    assert [(b["batch"], b["qty"]) for b in g["batches"]] == [("GM2405", 8), ("GM2510", 10)]     # oldest expiry first
    from api.models import StoreItem
    from sqlalchemy import select as _sel
    with session() as db:
        assert db.scalar(_sel(StoreItem).where(StoreItem.store_id == pid, StoreItem.sku == g["sku"])).stock == 32

    # the lab: the booking becomes a visit, referred by the doctor; a critical value goes back to the clinic
    with session() as db:
        x = db.get(Order, lo)
        x.status, x.done_at = "collected", now()
    lab_c = partner(f"lab{tag}@l.test")
    b = lab_c.get("/api/partner/lab/bookings", headers=H).json()["bookings"]
    assert b[0]["id"] == lo and b[0]["doctor"] == "S. Anand"
    v = lab_c.post(f"/api/partner/lab/bookings/{lo}/visit", headers=H).json()["visit"]
    assert v["referred"] == "Dr S. Anand" and v["orderId"] == lo
    assert v["refer"]["doctor"] == "S. Anand" and v["refer"]["phone"] == "04424400000"
    assert lab_c.get("/api/partner/lab/bookings", headers=H).json()["bookings"] == []
    lab_c.put(f"/api/partner/lab/visits/{v['id']}/results", headers=H, json={"values": {"creat": 1.6, "urea": 38, "uric": 6, "na": 139, "k": 6.8, "hba1c": 6.9}})
    lab_c.post(f"/api/partner/lab/visits/{v['id']}/checks", headers=H, json={"sample": True, "called": "Dr Anand at 11:04"})
    assert lab_c.post(f"/api/partner/lab/visits/{v['id']}/sign", headers=H).status_code == 200

    doc = partner(f"doc{tag}@c.test")
    desk = partner(f"desk{tag}@c.test")
    assert desk.get("/api/partner/clinic/alerts", headers=H).json()["alerts"] == []      # the doctor has 15 minutes first
    from api.carelink import escalate
    from api.models import CareAlert
    from sqlalchemy import select
    with session() as db:
        a = db.scalar(select(CareAlert).where(CareAlert.token_id == tid))
        a.t -= 16 * 60
        db.flush()
        assert escalate(db) == 1
    da = desk.get("/api/partner/clinic/alerts", headers=H).json()["alerts"]
    assert len(da) == 1 and da[0]["escalated"] and not da[0]["mine"]
    desk.post(f"/api/partner/clinic/alerts/{da[0]['id']}/seen", headers=H)               # the desk looking doesn't count as the doctor seeing it
    with session() as db:
        assert db.scalar(select(CareAlert).where(CareAlert.token_id == tid)).seen_at is None
    al = doc.get("/api/partner/clinic/alerts", headers=H).json()["alerts"]
    assert al[0]["mine"] and al[0]["token"] == tid
    assert len(al) == 1 and al[0]["member"] == "Ravi Kumar" and al[0]["values"][0]["name"]
    assert al[0]["phone"].endswith("9444018123") and "Atorva 10" in al[0]["meds"]
    assert partner(f"ph{tag}@p.test").get("/api/partner/clinic/alerts", headers=H).json()["alerts"] == []
    # the doctor changes the prescription from the alert: it stays sent, the pharmacy and the family see it changed
    r = doc.put(f"/api/partner/queue/{tid}/rx", headers=H, json={"items": [{"name": "Glycomet 500 SR", "strength": "500", "frequency": "bd", "duration": "90 days"},
                                                                        {"name": "Atorva 10", "frequency": "od", "duration": "90 days"}]})
    assert r.status_code == 200, r.text
    assert r.json()["rx"]["sent"]["pharmacy"] == po and r.json()["rx"]["changedAt"] and "Telma 40" in r.json()["rx"]["was"]
    o = next(x for x in partner(f"ph{tag}@p.test").get("/api/partner/orders", headers=H).json()["orders"] if x["id"] == po)
    assert o["erx"]["changed"]
    rp = doc.get("/api/partner/clinic/reports", headers=H).json()["reports"]
    assert len(rp) == 1 and rp[0]["kind"] == "critical" and "HbA1c" in rp[0]["tests"]
    pdf = doc.get(f"/api/partner/clinic/reports/{rp[0]['id']}.pdf", headers=H)
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    assert partner(f"ph{tag}@p.test").get(f"/api/partner/clinic/reports/{rp[0]['id']}.pdf", headers=H).status_code == 404
    doc.post(f"/api/partner/clinic/alerts/{al[0]['id']}/close", headers=H)
    assert doc.get("/api/partner/clinic/alerts", headers=H).json()["alerts"] == []

    # the family's tracker and who can see
    tr = fam.get(f"/api/v1/rx/visit/{tid}/track", headers=K).json()
    assert [s["k"] for s in tr["steps"]] == ["signed", "meds", "tests", "visit"] and tr["steps"][0]["title"] == "Prescription changed"
    assert tr["steps"][2]["done"] and tr["alert"]
    assert [w["what"] for w in tr["who"]][1:] == ["this order only", "these tests only"]
    # the family stops sharing with the doctor: the clinic no longer sees this prescription's reports
    rid = doc.get("/api/partner/clinic/reports", headers=H).json()["reports"][0]["id"]
    fam.post(f"/api/v1/rx/visit/{tid}/share", headers=K, json={"doctor": False})
    assert doc.get("/api/partner/clinic/reports", headers=H).json()["reports"] == []
    assert doc.get(f"/api/partner/clinic/reports/{rid}.pdf", headers=H).status_code == 404
    assert fam.get(f"/api/v1/rx/visit/{tid}/track", headers=K).json()["who"][0]["stopped"]
    fam.post(f"/api/v1/rx/visit/{tid}/share", headers=K, json={"doctor": True})
    assert len(doc.get("/api/partner/clinic/reports", headers=H).json()["reports"]) == 1


def test_cancelled_app_order_goes_back_on_the_shelf():
    tag, key, tid, pid, lid, cid = world()
    fam = TestClient(server.app)
    K = {"x-dokko-key": key}
    po = fam.post(f"/api/v1/rx/visit/{tid}/send", headers=K, json={"pharmacy": pid, "addr": {"line1": "12, 4th Cross St", "area": "Kasturba Nagar", "city": "Chennai", "pin": "600020", "lat": 13.0, "lng": 80.2}}).json()["sent"]["pharmacy"]
    ph = partner(f"ph{tag}@p.test")
    assert ph.post(f"/api/partner/orders/{po}/status", headers=H, json={"status": "cancelled", "note": "test"}).status_code == 200
    from api.models import StoreItem
    from sqlalchemy import select as _sel
    with session() as db:
        rows = {b.batch: b.qty for b in db.scalars(_sel(StockBatch).where(StockBatch.store_id == pid)).all()}
        assert rows == {"GM2405": 8, "GM2510": 42}
        assert db.scalar(_sel(StoreItem).where(StoreItem.store_id == pid, StoreItem.name == "Atorva 10")).stock == 50


def test_pharmacist_check_and_h1_from_app_orders():
    tag, key, tid, pid, lid, cid = world()
    with session() as db:
        for x in db.scalars(__import__("sqlalchemy").select(CatalogMed).where(CatalogMed.name == "Atorva 10")).all():
            x.schedule = "H1"
    fam = TestClient(server.app)
    po = fam.post(f"/api/v1/rx/visit/{tid}/send", headers={"x-dokko-key": key}, json={"pharmacy": pid, "addr": {"line1": "12, 4th Cross St", "area": "Kasturba Nagar", "city": "Chennai", "pin": "600020", "lat": 13.0, "lng": 80.2}}).json()["sent"]["pharmacy"]
    ph = partner(f"ph{tag}@p.test")
    with session() as db:
        u = db.scalar(__import__("sqlalchemy").select(PartnerUser).where(PartnerUser.email_ix == email_key(f"ph{tag}@p.test")))
        u.reg_no, u.verified = "TNPC-1234", True
    ph.post(f"/api/partner/orders/{po}/accept", headers=H)
    o = next(x for x in ph.get("/api/partner/orders", headers=H).json()["orders"] if x["id"] == po)
    assert o["h1Items"] == ["Atorva 10"] and o["needsVerify"]
    r = ph.post(f"/api/partner/orders/{po}/verify", headers=H, json={"doctor": "Dr S. Anand", "regNo": "TN-1", "rxDate": date.today().isoformat(), "checks": {"signature": True, "clash": True, "h1": True}})
    assert r.status_code == 200, r.text
    assert r.json()["checks"] == {"signature": True, "clash": True, "h1": True}
    h1 = ph.get("/api/partner/desk/h1", headers=H).json()["entries"]
    e = next(x for x in h1 if x.get("app"))
    assert e["name"] == "Atorva 10" and e["rxKind"] == "Digital · signed" and e["patient"] == "Ravi Kumar" and not e["missing"]
