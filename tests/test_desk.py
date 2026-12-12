"""The shop desk: counter bills, batch stock (oldest expiry first), purchases, returns, H1 register, GST, brief.

Run: python -m pytest -q tests/test_desk.py
"""
import os
import uuid
from datetime import date, timedelta

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_desk.db"

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
from api.db import Base, engine, session  # noqa: E402
from api.models import CatalogMed, PartnerUser, Store  # noqa: E402
from api.security import hash_pw  # noqa: E402

H = {"x-tht": "1"}
PW = "Zq!8vB#2mLp@9xT"
Base.metadata.create_all(engine)


def ym(months: int) -> str:
    d = date.today().replace(day=1)
    m = d.month - 1 + months
    return f"{d.year + m // 12}-{m % 12 + 1:02d}"


def shop():
    tag = uuid.uuid4().hex[:8]
    with session() as db:
        s = Store(kind="pharmacy", name=f"Sri Sai {tag}", city="Chennai", lat=13.0, lng=80.2, active=True, verified=True)
        db.add(s)
        db.flush()
        for role in ("owner", "staff"):
            db.add(PartnerUser(store_id=s.id, email=f"{role}{tag}@p.test", name=role.title(), role=role,
                               pw_hash=hash_pw(PW), active=True, must_change=False))
        for sku, name, sched in ((f"dolo{tag}", "Dolo 650", ""), (f"azi{tag}", "Azithral 500", "H"), (f"alp{tag}", "Alprax 0.25", "H1"), (f"x{tag}", "Thing X", "X")):
            if not db.get(CatalogMed, sku):
                db.add(CatalogMed(sku=sku, name=name + " " + tag, schedule=sched, rx=bool(sched), mrp=30))
    return s.id, tag


def client(email):
    c = TestClient(server.app)
    r = c.post("/api/partner/login", json={"email": email, "password": PW}, headers=H)
    assert r.status_code == 200, r.text
    return c


def buy(c, tag, lines, add=True, supplier="Lakshmi Distributors"):
    return c.post("/api/partner/desk/purchases", headers=H, json={"supplier": supplier, "invoiceNo": "LD/1", "date": date.today().isoformat(),
                                                                "dueDays": 30, "returnDays": 30, "lines": lines, "add": add})


def test_purchase_bill_fifo_and_gst():
    sid, tag = shop()
    o = client(f"owner{tag}@p.test")
    r = buy(o, tag, [
        {"sku": f"dolo{tag}", "name": "Dolo 650", "batch": "OLD", "exp": ym(8), "qty": 2, "rate": 24.1, "mrp": 33.6, "gst": 5},
        {"sku": f"dolo{tag}", "name": "Dolo 650", "batch": "NEW", "exp": ym(20), "qty": 10, "free": 1, "rate": 24.1, "mrp": 33.6, "gst": 5},
    ])
    assert r.status_code == 200, r.text
    p = r.json()["purchase"]
    assert p["taxable"] == 289.2 and p["tax"] == 14.46 and p["total"] == 304 and p["strips"] == 13
    b = o.post("/api/partner/desk/bills", headers=H, json={"lines": [{"sku": f"dolo{tag}", "qty": 3}], "discount": 10, "pay": "upi"})
    assert b.status_code == 200, b.text
    bill = b.json()["bill"]
    took = bill["lines"][0]["batches"]
    assert [t["batch"] for t in took] == ["OLD", "NEW"] and [t["qty"] for t in took] == [2, 1]
    assert bill["mrpTotal"] == 100.8 and bill["discount"] == 10.08 and bill["total"] == 91
    assert abs(bill["taxable"] + bill["tax"] - 90.72) < 0.02
    st = o.get("/api/partner/desk/stock", headers=H).json()
    row = next(x for x in st["items"] if x["sku"] == f"dolo{tag}")
    assert row["qty"] == 10 and [x["batch"] for x in row["batches"]] == ["NEW"]
    g = o.get("/api/partner/desk/gst", headers=H).json()
    assert g["bills"] == 1 and g["inputTax"] == 14.46 and g["byRate"][0]["rate"] == 5.0
    assert o.get("/api/partner/desk/gst/export?fmt=excel", headers=H).text.count("\n") == 2
    assert "<VOUCHER" in o.get("/api/partner/desk/gst/export?fmt=tally", headers=H).text


def test_stock_rules_rx_discount_offline_cancel():
    sid, tag = shop()
    o, st = client(f"owner{tag}@p.test"), client(f"staff{tag}@p.test")
    buy(o, tag, [{"sku": f"azi{tag}", "name": "Azithral 500", "batch": "AZ1", "exp": ym(12), "qty": 5, "rate": 86, "mrp": 119.5, "gst": 5},
                 {"sku": f"alp{tag}", "name": "Alprax 0.25", "batch": "AP1", "exp": ym(12), "qty": 5, "rate": 20, "mrp": 30, "gst": 5},
                 {"sku": f"x{tag}", "name": "Thing X", "batch": "X1", "exp": ym(12), "qty": 5, "rate": 20, "mrp": 30, "gst": 5}])
    # too many
    assert st.post("/api/partner/desk/bills", headers=H, json={"lines": [{"sku": f"azi{tag}", "qty": 9}], "rx": {"seen": True}}).status_code == 409
    # prescription medicine without the pharmacist's tick
    assert st.post("/api/partner/desk/bills", headers=H, json={"lines": [{"sku": f"azi{tag}", "qty": 1}]}).status_code == 400
    # staff discount cap
    assert st.post("/api/partner/desk/bills", headers=H, json={"lines": [{"sku": f"azi{tag}", "qty": 1}], "discount": 15, "rx": {"seen": True}}).status_code == 403
    # schedule X never
    assert st.post("/api/partner/desk/bills", headers=H, json={"lines": [{"sku": f"x{tag}", "qty": 1}], "rx": {"seen": True}}).status_code == 400
    # H1 without the doctor's name: allowed, flagged in the register, then completed
    r = st.post("/api/partner/desk/bills", headers=H, json={"lines": [{"sku": f"alp{tag}", "qty": 1}], "rx": {"seen": True, "patient": "Sundar V."}})
    assert r.status_code == 200, r.text
    bid = r.json()["bill"]["id"]
    h1 = o.get("/api/partner/desk/h1", headers=H).json()
    assert h1["gaps"] == 1 and h1["entries"][0]["missing"] == ["doctor"]
    o.post(f"/api/partner/desk/bills/{bid}/rx", headers=H, json={"doctor": "Dr. M. Iqbal", "reg": "TN-123"})
    assert o.get("/api/partner/desk/h1", headers=H).json()["gaps"] == 0
    # offline bill sent twice counts once, even past stock
    j = {"lines": [{"sku": f"azi{tag}", "qty": 7}], "offlineId": "dev1-42", "madeAt": 1}
    a = st.post("/api/partner/desk/bills", headers=H, json=j).json()
    b = st.post("/api/partner/desk/bills", headers=H, json=j).json()
    assert a["bill"]["id"] == b["bill"]["id"] and b["duplicate"] is True
    # cancel puts strips back
    c = st.post("/api/partner/desk/bills", headers=H, json={"lines": [{"sku": f"alp{tag}", "qty": 2}], "rx": {"seen": True, "patient": "A", "doctor": "B"}}).json()["bill"]
    left = lambda: next(x for x in o.get("/api/partner/desk/stock", headers=H).json()["items"] if x["sku"] == f"alp{tag}")["qty"]
    before = left()
    st.post(f"/api/partner/desk/bills/{c['id']}/cancel", headers=H)
    assert left() == before + 2
    # money is the owner's
    assert st.get("/api/partner/desk/gst", headers=H).status_code == 403
    assert st.get("/api/partner/desk/stock", headers=H).json()["kpi"]["value"] is None


def test_expiry_return_and_brief():
    sid, tag = shop()
    o = client(f"owner{tag}@p.test")
    buy(o, tag, [{"sku": f"dolo{tag}", "name": "Dolo 650", "batch": "SOON", "exp": ym(1), "qty": 4, "rate": 24, "mrp": 33.6, "gst": 5}],
        supplier="Apex Pharma")
    st = o.get("/api/partner/desk/stock", headers=H).json()
    row = next(x for x in st["items"] if x["sku"] == f"dolo{tag}")
    assert row["status"] == "expiring" and row["step"]["kind"] == "return"
    br = o.get("/api/partner/desk/brief", headers=H).json()
    assert br["money"] is True and isinstance(br["things"], list)
    r = o.post("/api/partner/desk/returns", headers=H, json={"batches": [row["batches"][0]["id"]]})
    assert r.status_code == 200 and r.json()["credit"] == 100.8
    row = next(x for x in o.get("/api/partner/desk/stock", headers=H).json()["items"] if x["sku"] == f"dolo{tag}")
    assert row["qty"] == 0


def test_desk_is_for_pharmacies_only():
    tag = uuid.uuid4().hex[:8]
    with session() as db:
        s = Store(kind="lab", name=f"Lab {tag}", city="Chennai", lat=13.0, lng=80.2, active=True, verified=True)
        db.add(s)
        db.flush()
        db.add(PartnerUser(store_id=s.id, email=f"l{tag}@p.test", name="L", role="owner", pw_hash=hash_pw(PW), active=True, must_change=False))
    c = client(f"l{tag}@p.test")
    assert c.get("/api/partner/desk/stock", headers=H).status_code == 404


def test_ask_reorder_and_staff_money():
    sid, tag = shop()
    o, st = client(f"owner{tag}@p.test"), client(f"staff{tag}@p.test")
    buy(o, tag, [{"sku": f"dolo{tag}", "name": "Dolo 650", "batch": "B1", "exp": ym(20), "qty": 10, "rate": 24, "mrp": 33.6, "gst": 5}])
    for _ in range(3):
        o.post("/api/partner/desk/bills", headers=H, json={"lines": [{"sku": f"dolo{tag}", "qty": 3}]})
    a = o.post("/api/partner/ask2", headers=H, json={"q": "What should I reorder?"}).json()
    assert a["action"]["kind"] == "po" and a["items"][0]["title"] == "Dolo 650"
    assert "owner" in st.post("/api/partner/ask2", headers=H, json={"q": "how were sales yesterday"}).json()["answer"]
    assert "Discount" not in " ".join(st.get("/api/partner/ask/suggest", headers=H).json()["suggest"])


def test_plan_request_and_branches():
    sid, tag = shop()
    with session() as db:
        db.get(Store, sid).owner_email = f"boss{tag}@p.test"
        db.add(Store(kind="pharmacy", name=f"Branch {tag}", city="Chennai", area="Velachery", lat=13.0, lng=80.2,
                     active=True, verified=True, owner_email=f"BOSS{tag}@p.test"))
    o, st = client(f"owner{tag}@p.test"), client(f"staff{tag}@p.test")
    r = o.get("/api/partner/plan", headers=H).json()
    assert r["plan"] == "listed" and r["invoices"] == [] and r["prices"]["daily"] == 499 and r["prices"]["listed"] == 0   # the SaaS price list (11 Dec 2026)
    assert st.post("/api/partner/plan/request", headers=H, json={"plan": "daily"}).status_code == 403
    assert o.post("/api/partner/plan/request", headers=H, json={"plan": "daily"}).json()["requested"]["plan"] == "daily"
    assert o.get("/api/partner/plan", headers=H).json()["requested"]["plan"] == "daily"
    assert o.post("/api/partner/plan/request", headers=H, json={"plan": "listed"}).json()["requested"] is None
    b = o.get("/api/partner/branches", headers=H).json()["branches"]
    assert len(b) == 2 and sum(x["here"] for x in b) == 1
    assert st.get("/api/partner/branches", headers=H).json()["branches"] == []
    br = o.get("/api/partner/desk/brief", headers=H).json()
    assert len(br["branches"]) == 2 and br["allSalesY"] == 0
    other = next(x["id"] for x in b if not x["here"])
    from api.models import StockBatch, StoreItem
    from sqlalchemy import select
    with session() as db:
        db.add_all([StockBatch(store_id=sid, sku=f"mv{tag}", name="Dolo 650", batch="B1", exp="2027-03", qty=6, mrp=30, cost=20),
                    StockBatch(store_id=sid, sku=f"mv{tag}", name="Dolo 650", batch="B2", exp="2027-09", qty=10, mrp=30, cost=20)])
    assert st.post("/api/partner/desk/transfer", headers=H, json={"to": other, "sku": f"mv{tag}", "qty": 2}).status_code == 403
    assert o.post("/api/partner/desk/transfer", headers=H, json={"to": other, "sku": f"mv{tag}", "qty": 99}).status_code == 400
    r = o.post("/api/partner/desk/transfer", headers=H, json={"to": other, "sku": f"mv{tag}", "qty": 8}).json()
    assert r["moved"] == 8 and [l["batch"] for l in r["lines"]] == ["B1", "B2"]
    with session() as db:
        here = db.scalar(select(StoreItem).where(StoreItem.store_id == sid, StoreItem.sku == f"mv{tag}"))
        there = db.scalar(select(StoreItem).where(StoreItem.store_id == other, StoreItem.sku == f"mv{tag}"))
        assert here.stock == 8 and there.stock == 8 and there.name == "Dolo 650"


def test_activity_people_and_delivery():
    sid, tag = shop()
    o, st = client(f"owner{tag}@p.test"), client(f"staff{tag}@p.test")
    buy(o, tag, [{"name": "Dolo 650", "sku": f"dolo{tag}", "batch": "D1", "exp": "08/2027", "qty": 50, "rate": 20, "mrp": 30, "gst": 12}])
    b = o.post("/api/partner/desk/bills", headers=H, json={"lines": [{"sku": f"dolo{tag}", "qty": 3}], "discount": 10, "pay": "upi"}).json()["bill"]
    o.post(f"/api/partner/desk/bills/{b['id']}/cancel", headers=H)
    ev = o.get("/api/partner/activity", headers=H).json()
    kinds = [e["kind"] for e in ev["events"]]
    assert {"bill", "discount", "cancel", "purchase"} <= set(kinds), kinds
    assert all(e["who"] for e in ev["events"])
    assert o.get("/api/partner/activity?kind=discount", headers=H).json()["events"][0]["text"].startswith(f"Bill {b['no']}")
    assert st.get("/api/partner/activity", headers=H).status_code == 403
    # people: everyone with role and last in; invite a delivery person
    r = o.post("/api/partner/techs", headers=H, json={"role": "delivery", "name": "Prakash D", "phone": "98" + tag[:8].translate(str.maketrans("abcdef", "123456"))})
    assert r.status_code == 200, r.text
    ppl = o.get("/api/partner/people", headers=H).json()["people"]
    assert {p["role"] for p in ppl} == {"owner", "staff", "delivery"} and any(p["you"] for p in ppl)
    assert st.get("/api/partner/people", headers=H).status_code == 403
    assert any(e["kind"] == "team" for e in o.get("/api/partner/activity", headers=H).json()["events"])
    # delivery can't use the counter
    from api.models import PartnerUser
    from api.security import hash_pw
    from sqlalchemy import select
    with session() as db:
        d = db.scalar(select(PartnerUser).where(PartnerUser.store_id == sid, PartnerUser.role == "delivery"))
        d.pw_hash, d.invite_hash, d.email = hash_pw(PW), "", f"del{tag}@p.test"
    dl = client(f"del{tag}@p.test")
    assert dl.get("/api/partner/desk/stock", headers=H).status_code == 403


def test_count_stock():
    sid, tag = shop()
    o, st = client(f"owner{tag}@p.test"), client(f"staff{tag}@p.test")
    buy(o, tag, [{"name": "Dolo 650", "sku": f"dolo{tag}", "batch": "D1", "exp": "08/2027", "qty": 10, "rate": 20, "mrp": 30, "gst": 12},
                 {"name": "Dolo 650", "sku": f"dolo{tag}", "batch": "D2", "exp": "12/2027", "qty": 10, "rate": 20, "mrp": 30, "gst": 12}])
    assert st.post("/api/partner/desk/count", headers=H, json={"lines": [{"sku": f"dolo{tag}", "counted": 1}]}).status_code == 403
    r = o.post("/api/partner/desk/count", headers=H, json={"lines": [{"sku": f"dolo{tag}", "counted": 16}]}).json()
    assert r["lines"][0]["diff"] == -4 and r["short"] == 80 and r["extra"] == 0
    from api.models import StockBatch, StoreItem
    from sqlalchemy import select
    with session() as db:
        q = {b.batch: b.qty for b in db.scalars(select(StockBatch).where(StockBatch.store_id == sid)).all()}
        assert q == {"D1": 6, "D2": 10}
        assert db.scalar(select(StoreItem).where(StoreItem.store_id == sid, StoreItem.sku == f"dolo{tag}")).stock == 16
    r = o.post("/api/partner/desk/count", headers=H, json={"lines": [{"sku": f"dolo{tag}", "counted": 18}]}).json()
    assert r["lines"][0]["diff"] == 2 and r["extra"] == 40
    with session() as db:
        assert {b.batch: b.qty for b in db.scalars(select(StockBatch).where(StockBatch.store_id == sid)).all()}["D2"] == 12
    assert any(e["text"].startswith("Stock count saved") for e in o.get("/api/partner/activity?kind=stock", headers=H).json()["events"])
