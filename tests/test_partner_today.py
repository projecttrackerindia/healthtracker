"""Partner Today dashboard, earnings ledger and bulk report matching (api/pops.py).

Run: python -m pytest -q tests/test_partner_today.py
"""
import os
import uuid
from datetime import datetime, timedelta, timezone

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_partner_today.db"

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
from api.db import Base, engine, session  # noqa: E402
from api.models import (Admin, Household, Order, PartnerUser, Payout, Person, Store, StoreItem, Token,  # noqa: E402
                        now)
from api.pops import level, score  # noqa: E402
from api.security import hash_pw  # noqa: E402

H = {"x-tht": "1"}
PW = "Zq!8vB#2mLp@9xT"
IST = timezone(timedelta(hours=5, minutes=30))
Base.metadata.create_all(engine)
MONTH = datetime.now(IST).strftime("%Y-%m")


def mkpdf(lines):
    """A one-page text PDF, written by hand so the test needs no PDF library."""
    esc = lambda s: s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")  # noqa: E731
    stream = "BT /F1 12 Tf 72 760 Td 14 TL " + " ".join(f"({esc(x)}) Tj T*" for x in lines) + " ET"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode()
    x = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode() + "".join(f"{o:010d} 00000 n \n" for o in offs).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{x}\n%%EOF\n".encode()
    return out


def a_store(kind="lab", pct=None):
    tag = uuid.uuid4().hex[:8]
    with session() as db:
        s = Store(kind=kind, name=f"Lucid {tag}", city="Hyderabad", lat=17.44, lng=78.35, active=True, commission_pct=pct)
        db.add(s)
        db.flush()
        owner = PartnerUser(store_id=s.id, email=f"o{tag}@lab.test", name="Owner", role="owner", pw_hash=hash_pw(PW), active=True, must_change=False)
        staff = PartnerUser(store_id=s.id, email=f"s{tag}@lab.test", name="Desk", role="staff", pw_hash=hash_pw(PW), active=True, must_change=False)
        tech = PartnerUser(store_id=s.id, email=f"t{tag}@lab.test", name="Ravi", role="tech", pw_hash=hash_pw(PW), active=True, must_change=False)
        h = Household(key=uuid.uuid4().hex, name="Meera's family", city="Hyderabad")
        db.add_all([owner, staff, tech, h])
        db.flush()
        return {"sid": s.id, "owner": owner.email, "staff": staff.email, "tech": tech.email, "techId": tech.id, "hid": h.id}


def order(st, status, total=500, payment="cod", kind="lab", member="Meera", created=None, sample="", addr=None, member_id=None, items=None, timeline=None):
    with session() as db:
        o = Order(household_id=st["hid"], store_id=st["sid"], kind=kind, status=status, total=total, payment=payment,
                  items=items if items is not None else [{"code": "hba1c", "name": "HbA1c", "price": total}], member=member,
                  created=created or now(), sample_id=sample, addr=addr, member_id=member_id,
                  timeline=timeline if timeline is not None else ([{"s": status, "t": now()}] if status in ("ready", "delivered") else []))
        db.add(o)
        db.flush()
        return o.id


def login(email):
    c = TestClient(server.app)
    c.__enter__()
    r = c.post("/api/partner/login", headers=H, json={"email": email, "password": PW})
    assert r.status_code == 200, r.text
    return c


# ---------------------------------------------------------------------------------------------- Today
def test_today_sorts_the_days_orders_into_new_waiting_on_you_moving_and_done():
    st = a_store("lab")
    new = order(st, "placed")
    rep = order(st, "collected")
    going = order(st, "en_route")
    done = order(st, "ready", total=700)
    t = login(st["owner"]).get("/api/partner/today").json()
    ids = lambda k: [x["id"] for x in t["orders"][k]]  # noqa: E731
    assert new in ids("new") and rep in ids("act") and going in ids("going") and done in ids("done")
    keys = {a["key"] for a in t["actions"]}
    assert {"confirm", "reports"} <= keys
    accept = next(x for x in t["orders"]["new"] if x["id"] == new)
    assert any(n["to"] == "confirmed" for n in accept["next"])
    assert t["money"]["today"]["gross"] == 700 and t["money"]["week"]["gross"] >= 700


def test_today_shows_money_only_to_the_owner_and_managers():
    st = a_store("lab")
    order(st, "ready", total=900)
    t = login(st["staff"]).get("/api/partner/today").json()
    assert t["money"] is None
    assert login(st["staff"]).get("/api/partner/ledger").status_code == 403


def test_today_never_shows_another_partners_orders():
    a, b = a_store("lab"), a_store("lab")
    mine = order(a, "placed")
    theirs = order(b, "placed")
    t = login(a["owner"]).get("/api/partner/today").json()
    every = [x["id"] for k in ("new", "act", "going", "done") for x in t["orders"][k]]
    assert mine in every and theirs not in every


def test_a_technician_sees_only_their_own_visits_and_no_money():
    st = a_store("lab")
    with session() as db:
        o = Order(household_id=st["hid"], store_id=st["sid"], kind="lab", status="assigned", total=400, items=[], agent_id=st["techId"], created=now())
        o2 = Order(household_id=st["hid"], store_id=st["sid"], kind="lab", status="assigned", total=400, items=[], created=now())
        db.add_all([o, o2])
        db.flush()
        mine, other = o.id, o2.id
    t = login(st["tech"]).get("/api/partner/today").json()
    every = [x["id"] for k in ("new", "act", "going") for x in t["orders"][k]]
    assert mine in every and other not in every and t["money"] is None and t["actions"] == []


def test_pharmacy_today_lists_low_stock_and_prescriptions_to_check():
    st = a_store("pharmacy")
    with session() as db:
        db.add(StoreItem(store_id=st["sid"], sku="para500", name="Paracetamol 500", mrp=30, price=28, stock=3))
    oid = order(st, "checking", kind="medicine", items=[{"sku": "amox", "name": "Amoxicillin", "qty": 1, "price": 90, "rx": True}])
    t = login(st["owner"]).get("/api/partner/today").json()
    keys = {a["key"]: a for a in t["actions"]}
    assert "low" in keys and "rx" in keys
    row = next(x for x in t["orders"]["act"] if x["id"] == oid)
    assert row["needsVerify"]


def test_clinic_today_counts_tokens_and_average_wait():
    st = a_store("hospital")
    from api.queue import today as qday
    with session() as db:
        d = PartnerUser(store_id=st["sid"], email=f"d{uuid.uuid4().hex[:6]}@cl.test", name="Dr Rao", role="doctor", pw_hash=hash_pw(PW),
                        active=True, must_change=False, fee=400)
        db.add(d)
        db.flush()
        t0 = now() - 1800
        db.add_all([Token(store_id=st["sid"], doctor_id=d.id, household_id="", member="A", day=qday(), number=1, state="done", created=t0, called_at=t0 + 600, paid="cash"),
                    Token(store_id=st["sid"], doctor_id=d.id, household_id="", member="B", day=qday(), number=2, state="in", created=t0, called_at=t0 + 1200),
                    Token(store_id=st["sid"], doctor_id=d.id, household_id="", member="C", day=qday(), number=3, state="waiting", created=now())])
    t = login(st["owner"]).get("/api/partner/today").json()
    tk = t["tokens"]
    assert tk["waiting"] == 1 and tk["inRoom"] == 1 and tk["done"] == 1 and tk["avgWait"] is not None
    assert tk["doctors"][0]["now"]["number"] == 2 and tk["doctors"][0]["next"] == 3
    assert t["money"]["op"]["today"]["desk"] == {"n": 1, "amount": 400}


# ---------------------------------------------------------------------------------------------- ledger
def test_ledger_matches_the_admins_monthly_settlement_to_the_rupee():
    st = a_store("lab", pct=7.5)
    order(st, "ready", total=333, payment="cod")
    order(st, "ready", total=1001, payment="online")
    order(st, "ready", total=499, payment="online")
    order(st, "refunded", total=250, payment="online")
    c = login(st["owner"])
    lo = f"{MONTH}-01"
    hi = (datetime.strptime(lo, "%Y-%m-%d") + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    L = c.get(f"/api/partner/ledger?frm={lo}&to={hi:%Y-%m-%d}").json()
    from api.db import session as _s
    from api.network import settlement_rows
    with _s() as db:
        row = next(x for x in settlement_rows(db, MONTH) if x["storeId"] == st["sid"])
    t = L["totals"]
    assert (t["gross"], t["fee"], t["weOweYou"], t["youOweUs"], t["refunds"]) == (row["gross"], row["fee"], row["payableToPartner"], row["dueFromPartner"], row["refunds"])
    assert t["orders"] == row["orders"] == 3
    cash = next(x for x in L["orders"] if x["amount"] == 333)
    assert abs(cash["youOweUs"] - 333 * 0.075) < 0.011 and cash["weOweYou"] == 0
    assert all(x["payout"]["status"] == "open" for x in L["orders"])
    m = next(x for x in L["months"] if x["month"] == MONTH)
    assert m["net"] == row["net"]


def test_a_settled_month_shows_the_payout_the_admin_recorded():
    st = a_store("lab", pct=5)
    last = (datetime.now(IST).replace(day=1) - timedelta(days=1))
    t_last = int(last.replace(hour=12).timestamp())
    order(st, "ready", total=1000, payment="online", created=t_last)
    with session() as db:
        db.add(Payout(store_id=st["sid"], month=last.strftime("%Y-%m"), orders_n=1, gross=1000, fee_pct=5, fee=50, payable=950, due_from=0, net=950,
                      status="paid", ref="UTR12345", paid_at=now(), paid_by="admin@x"))
    L = login(st["owner"]).get(f"/api/partner/ledger?frm={last:%Y-%m-%d}&to={last:%Y-%m-%d}").json()
    p = L["orders"][0]["payout"]
    assert p["status"] == "paid" and p["ref"] == "UTR12345" and p["at"]
    assert L["days"][0]["gross"] == 1000 and L["days"][0]["fee"] == 50


def test_an_unsettled_past_month_says_payout_pending_and_nothing_more():
    st = a_store("lab", pct=5)
    last = (datetime.now(IST).replace(day=1) - timedelta(days=1))
    order(st, "ready", total=800, payment="online", created=int(last.replace(hour=12).timestamp()))
    L = login(st["owner"]).get(f"/api/partner/ledger?frm={last:%Y-%m-%d}&to={last:%Y-%m-%d}").json()
    p = L["orders"][0]["payout"]
    assert p["status"] == "pending" and p["label"] == "Payout pending" and "ref" not in p


def test_ledger_csv_is_a_download_and_cannot_carry_a_spreadsheet_formula():
    st = a_store("lab")
    order(st, "ready", total=600, member="=HYPERLINK(1)")
    r = login(st["owner"]).get("/api/partner/ledger.csv")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    assert "'=HYPERLINK" in r.text and "\n=HYPERLINK" not in r.text and ",=HYPERLINK" not in r.text
    assert r.text.splitlines()[0].startswith("date,time,order_id")


def test_ledger_refuses_bad_ranges():
    st = a_store("lab")
    c = login(st["owner"])
    assert c.get("/api/partner/ledger?frm=2026-01-10&to=2026-01-01").status_code == 400
    assert c.get("/api/partner/ledger?frm=2026-01-01&to=2026-12-01").status_code == 400
    assert c.get("/api/partner/ledger?frm=nope").status_code == 400


# ---------------------------------------------------------------------------------------------- matching
def test_scoring_needs_more_than_a_first_name():
    c = {"id": "O1234ABCDE", "short": "34ABCDE"[-6:], "sample": "BC 778812", "names": ["MEERA RAO"], "phone": "9840012345", "dob": [], "tests": ["HBA1C"]}
    s1, why1 = score("REPORT MEERA", "", "", c)
    assert s1 < 0.6 and why1 == ["first name"]
    s2, _ = score("BC 778812 RESULT", "", "", c)
    assert s2 >= 0.9
    s3, why3 = score("MEERA RAO MOBILE 98400 12345", "9840012345", "", c)
    assert 0.6 <= s3 < 0.9 and "phone number" in why3
    assert level(0.97, 0.97) == "low" and level(0.97, 0.3) == "high" and level(0.8, 0.2) == "medium"


def _match(c, data, name, mime="application/pdf"):
    r = c.post("/api/partner/reports/match", content=data, headers={"content-type": mime, "x-file-name": name})
    assert r.status_code == 200, r.text
    return r.json()


def test_a_report_is_matched_by_the_sample_id_in_its_file_name():
    st = a_store("lab")
    a = order(st, "collected", sample="BC778812", member="Meera")
    order(st, "collected", sample="BC778813", member="Arjun")
    m = _match(login(st["owner"]), mkpdf(["Lab report"]), "BC778812_report.pdf")
    assert m["level"] == "high" and m["best"] == a and "sample ID" in m["matches"][0]["why"]


def test_a_report_is_matched_by_the_name_phone_and_birth_date_printed_on_it():
    st = a_store("lab")
    from api.family import encrypt
    with session() as db:
        p = Person(household_id=st["hid"], name="Meera Rao", blob=encrypt({"dob": "1988-04-09"}))
        db.add(p)
        db.flush()
        pid = p.id
    a = order(st, "processing", member="Meera", member_id=pid, addr={"name": "Meera Rao", "phone": "+91 98400 12345"})
    order(st, "processing", member="Meera", addr={"name": "Meera Iyer", "phone": "9000000000"})
    m = _match(login(st["owner"]), mkpdf(["Patient: Meera Rao", "Mobile: 98400-12345", "DOB: 09/04/1988", "HbA1c 6.8 %"]), "scan001.pdf")
    assert m["read"] and m["best"] == a and m["level"] == "high"
    assert {"full name", "phone number", "date of birth"} <= set(m["matches"][0]["why"])


def test_a_name_alone_is_never_a_confident_match():
    st = a_store("lab")
    order(st, "collected", member="Meera")
    m = _match(login(st["owner"]), mkpdf(["Patient: Meera"]), "report.pdf")
    assert m["level"] == "low" and m["best"] == ""


def test_two_bookings_that_look_alike_are_left_for_a_person_to_choose():
    st = a_store("lab")
    order(st, "collected", member="Meera", addr={"name": "Meera Rao", "phone": "9840012345"})
    order(st, "collected", member="Meera", addr={"name": "Meera Rao", "phone": "9840012345"})
    m = _match(login(st["owner"]), mkpdf(["Meera Rao 9840012345"]), "r.pdf")
    assert m["level"] == "low" and m["best"] == "" and len(m["matches"]) == 2


def test_matching_never_looks_at_another_labs_bookings():
    a, b = a_store("lab"), a_store("lab")
    order(b, "collected", sample="ZZ445566")
    m = _match(login(a["owner"]), mkpdf(["x"]), "ZZ445566.pdf")
    assert m["matches"] == [] and m["level"] == "low"


def test_technicians_cannot_use_the_matcher_and_odd_files_are_refused():
    st = a_store("lab")
    t = login(st["tech"])
    assert t.post("/api/partner/reports/match", content=mkpdf(["x"]), headers={"content-type": "application/pdf"}).status_code == 403
    o = login(st["owner"])
    assert o.post("/api/partner/reports/match", content=b"hello", headers={"content-type": "text/plain"}).status_code == 415


def test_the_matched_report_still_goes_out_through_the_usual_delivery():
    """Matching sends nothing; the report reaches the family only through PUT /orders/{id}/report, as before."""
    st = a_store("lab")
    a = order(st, "collected", sample="BC990011")
    c = login(st["owner"])
    pdf = mkpdf(["Sample BC990011", "HbA1c 6.1 %"])
    m = _match(c, pdf, "BC990011.pdf")
    with session() as db:
        assert db.get(Order, a).status == "collected"
    r = c.put(f"/api/partner/orders/{m['best']}/report", content=pdf, headers={"content-type": "application/pdf", "x-file-name": "BC990011.pdf"})
    assert r.status_code == 200, r.text
    with session() as db:
        assert db.get(Order, a).status == "ready"
