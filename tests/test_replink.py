"""Report links: a lab's signed report opened without the app, then saved to a family.

Run: python -m pytest -q tests/test_replink.py
"""
import os
import uuid

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_replink.db"

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
from api.db import Base, engine, session  # noqa: E402
from api.models import LabTest, PartnerUser, ReportLink, Store  # noqa: E402
from api.security import hash_pw  # noqa: E402

H = {"x-tht": "1"}
PW = "Zq!8vB#2mLp@9xT"
Base.metadata.create_all(engine)


def lab():
    tag = uuid.uuid4().hex[:8]
    with session() as db:
        s = Store(kind="lab", name=f"Nila {tag}", city="Chennai", area="Adyar", lat=13.0, lng=80.2, active=True, verified=True)
        db.add(s)
        db.flush()
        db.add(PartnerUser(store_id=s.id, email=f"owner{tag}@l.test", name="Dr. Meena", role="owner", pw_hash=hash_pw(PW), active=True, must_change=False))
        for code, name, price in (("hba1c", "HbA1c", 550), ("glu_f", "Fasting glucose", 120)):
            db.add(LabTest(store_id=s.id, code=code, name=name, price=price))
        db.commit()
    c = TestClient(server.app)
    assert c.post("/api/partner/login", json={"email": f"owner{tag}@l.test", "password": PW}, headers=H).status_code == 200
    return c


def signed(c, phone="9444018123"):
    v = c.post("/api/partner/lab/visits", headers=H, json={"name": "Ravi Kumar", "age": 52, "sex": "M", "phone": phone, "tests": ["hba1c", "glu_f"], "pay": "cash"}).json()["visit"]
    c.put(f"/api/partner/lab/visits/{v['id']}/results", headers=H, json={"values": {"hba1c": 7.1, "glu_f": 92}})
    r = c.post(f"/api/partner/lab/visits/{v['id']}/sign", headers=H)
    assert r.status_code == 200, r.text
    return v["id"], r.json()["link"]


def family(name="Ravi Kumar"):
    c = TestClient(server.app)
    c.__enter__()
    c.headers.update(H)
    u = uuid.uuid4().hex[:8]
    r = c.post("/api/v1/auth/signup/start", json={"name": name, "email": f"{u}@example.com", "phone": "9" + str(uuid.uuid4().int)[-9:].zfill(9), "password": PW, "terms": True})
    r = c.post("/api/v1/auth/signup/verify", json={"flow": r.json()["flow"], "code": r.json()["demo"]})
    assert r.status_code == 200, r.text
    c.pid = c.post("/api/v2/people", json={"name": name, "profile": {"sex": "male", "dob": "1974-03-12"}}).json()["id"]
    return c


def test_signing_makes_a_link_that_opens_with_last_four_digits():
    c = lab()
    vid, link = signed(c)
    assert link["live"] and link["phone"] and "/r/" in link["url"]
    code = link["url"].rsplit("/", 1)[1]
    p = TestClient(server.app)
    page = p.get(f"/r/{code}")
    assert page.status_code == 200 and "Open your report" in page.text and "noindex" in page.headers.get("x-robots-tag", "")
    m = p.get(f"/api/pub/r/{code}/meta").json()
    assert m["needDigits"] and m["lab"].startswith("Nila") and "rows" not in m and "patient" not in m
    assert p.post(f"/api/pub/r/{code}/open", json={"last4": "0000"}, headers=H).status_code == 403
    d = p.post(f"/api/pub/r/{code}/open", json={"last4": "8123"}, headers=H)
    assert d.status_code == 200, d.text
    j = d.json()
    rows = {x["code"]: x for x in j["rows"]}
    assert rows["hba1c"]["flag"] == "high" and rows["hba1c"]["value"] == "7.1" and rows["glu_f"]["flag"] == "normal" and rows["glu_f"]["ref"]
    assert j["patient"]["name"] == "Ravi Kumar" and "phone" not in str(j).lower()
    # the PDF needs the key the open step gave
    assert p.post(f"/api/pub/r/{code}/pdf", json={"key": "nope"}, headers=H).status_code == 403
    assert p.post(f"/api/pub/r/{code}/pdf", json={"key": j["key"]}, headers=H).content[:4] == b"%PDF"
    s = c.get("/api/partner/lab/sent").json()
    assert s["week"] == {"sent": 1, "opened": 1, "saved": 0} and s["rows"][0]["link"]["opens"] == 1 and "9444018123" not in str(s)
    assert c.get(f"/api/partner/lab/links/{link['id']}/qr.svg").text.lstrip().startswith("<")
    # signing again does not make a second link
    assert c.post(f"/api/partner/lab/visits/{vid}/sign", headers=H).status_code == 200
    with session() as db:
        assert db.query(ReportLink).filter(ReportLink.visit_id == vid).count() == 1


def test_five_wrong_tries_lock_the_link_and_the_lab_can_send_a_new_one():
    c = lab()
    vid, link = signed(c, "9444011111")
    code = link["url"].rsplit("/", 1)[1]
    p = TestClient(server.app)
    for _ in range(5):
        assert p.post(f"/api/pub/r/{code}/open", json={"last4": "9999"}, headers=H).status_code == 403
    assert p.post(f"/api/pub/r/{code}/open", json={"last4": "1111"}, headers=H).status_code == 423
    new = c.post(f"/api/partner/lab/visits/{vid}/link", headers=H).json()["link"]
    code2 = new["url"].rsplit("/", 1)[1]
    assert code2 != code and p.get(f"/api/pub/r/{code}/meta").status_code == 404
    assert p.post(f"/api/pub/r/{code2}/open", json={"last4": "1111"}, headers=H).status_code == 200


def test_an_ended_or_unknown_link_says_so():
    c = lab()
    vid, link = signed(c, "9444022222")
    code = link["url"].rsplit("/", 1)[1]
    with session() as db:
        x = db.query(ReportLink).filter(ReportLink.id == link["id"]).one()
        x.expires = 1
        db.commit()
    p = TestClient(server.app)
    assert p.post(f"/api/pub/r/{code}/open", json={"last4": "2222"}, headers=H).status_code == 404
    assert p.get("/api/pub/r/notarealcode1/meta").status_code == 404


def test_save_to_my_family_files_the_report_once_under_the_chosen_person():
    c = lab()
    vid, link = signed(c, "9444033333")
    code = link["url"].rsplit("/", 1)[1]
    key = TestClient(server.app).post(f"/api/pub/r/{code}/open", json={"last4": "3333"}, headers=H).json()["key"]
    assert TestClient(server.app).post(f"/api/v2/report-links/{code}/claim", json={"key": key, "person": "x"}, headers=H).status_code == 401
    f = family()
    assert f.post(f"/api/v2/report-links/{code}/claim", json={"key": "bad", "person": f.pid}).status_code == 403
    r = f.post(f"/api/v2/report-links/{code}/claim", json={"key": key, "person": f.pid})
    assert r.status_code == 200, r.text
    def reports():
        j = f.get(f"/api/v2/people/{f.pid}/records").json()
        return [x for x in (j["records"] if isinstance(j, dict) else j) if x["kind"] == "report"]
    recs = reports()
    assert len(recs) == 1, recs
    d = recs[0].get("data") or recs[0]
    assert d["lab"].startswith("Nila") and {x["code"]: x["flag"] for x in d["findings"]} == {"hba1c": "high", "glu_f": "normal"}
    again = f.post(f"/api/v2/report-links/{code}/claim", json={"key": key, "person": f.pid}).json()
    assert again.get("already") and len(reports()) == 1
    # another family cannot file it under someone they do not manage
    g = family("Someone Else")
    assert g.post(f"/api/v2/report-links/{code}/claim", json={"key": key, "person": f.pid}).status_code in (403, 404)
    assert c.get("/api/partner/lab/sent").json()["week"]["saved"] == 1


def test_a_lab_with_its_own_software_uploads_a_signed_pdf():
    c = lab()
    pdf = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
    assert c.post("/api/partner/lab/links/upload", files={"file": ("r.txt", b"hello", "text/plain")}, data={"name": "Lakshmi", "phone": "9444044444"}).status_code == 400
    assert c.post("/api/partner/lab/links/upload", files={"file": ("r.pdf", pdf, "application/pdf")}, data={"name": "Lakshmi", "phone": "944"}).status_code == 400
    r = c.post("/api/partner/lab/links/upload", files={"file": ("r.pdf", pdf, "application/pdf")}, data={"name": "Lakshmi", "phone": "9444044444", "sex": "F"})
    assert r.status_code == 200, r.text
    code = r.json()["link"]["url"].rsplit("/", 1)[1]
    p = TestClient(server.app)
    j = p.post(f"/api/pub/r/{code}/open", json={"last4": "4444"}, headers=H).json()
    assert j["rows"] == [] and j["patient"]["name"] == "Lakshmi"
    got = p.post(f"/api/pub/r/{code}/pdf", json={"key": j["key"]}, headers=H)
    assert got.content == pdf, got.text
    rows = c.get("/api/partner/lab/sent").json()["rows"]
    assert rows[0]["tests"] == ["Uploaded PDF"] and rows[0]["name"] == "Lakshmi"
    f = family("Lakshmi")
    assert f.post(f"/api/v2/report-links/{code}/claim", json={"key": j["key"], "person": f.pid}).status_code == 200


def test_recheck_reminder_reaches_the_family_and_the_lab_sees_only_a_count():
    from datetime import datetime, timedelta

    from api import reminders
    from api.models import Notice
    c = lab()
    vid, link = signed(c, "9444055555")
    code = link["url"].rsplit("/", 1)[1]
    key = TestClient(server.app).post(f"/api/pub/r/{code}/open", json={"last4": "5555"}, headers=H).json()["key"]
    f = family()
    rid = f.post(f"/api/v2/report-links/{code}/claim", json={"key": key, "person": f.pid}).json()["record"]
    now_dt = datetime.now(reminders.IST).replace(hour=9, minute=5)
    tmr = (now_dt + timedelta(days=1)).strftime("%Y-%m-%d")
    r = f.post(f"/api/v2/people/{f.pid}/records", json={"kind": "visitnote", "day": now_dt.strftime("%Y-%m-%d"),
                                                          "data": {"doctor": "Recheck HbA1c", "place": "Lab test", "follow": tmr, "note": "Recheck HbA1c",
                                                                   "recheck": {"code": "hba1c", "test": "HbA1c", "rid": rid}}})
    assert r.status_code == 200, r.text
    s = c.get("/api/partner/lab/sent").json()
    assert s["recheck"] == 1 and tmr not in str(s)   # a count for the lab; never the date or who
    with session() as db:
        reminders.daily_people(db, now_dt)
        db.commit()
        titles = [n.title for n in db.query(Notice).all()]
    assert any(t == "Recheck HbA1c tomorrow" for t in titles), titles
    assert not any("Follow-up tomorrow with Recheck" in t for t in titles)
    # removing the reminder clears the lab's count
    assert f.delete(f"/api/v2/records/{r.json()['id']}").status_code == 200
    assert c.get("/api/partner/lab/sent").json()["recheck"] == 0


def test_an_uploaded_pdf_is_marked_saved_without_filing_an_empty_record():
    c = lab()
    pdf = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
    code = c.post("/api/partner/lab/links/upload", files={"file": ("r.pdf", pdf, "application/pdf")}, data={"name": "Lakshmi", "phone": "9444066666"}).json()["link"]["url"].rsplit("/", 1)[1]
    key = TestClient(server.app).post(f"/api/pub/r/{code}/open", json={"last4": "6666"}, headers=H).json()["key"]
    f = family("Lakshmi")
    r = f.post(f"/api/v2/report-links/{code}/claim", json={"key": key, "person": f.pid, "mark": True})
    assert r.status_code == 200 and r.json()["record"] == ""
    j = f.get(f"/api/v2/people/{f.pid}/records").json()
    assert not [x for x in (j["records"] if isinstance(j, dict) else j) if x["kind"] == "report"]
    assert c.get("/api/partner/lab/sent").json()["week"]["saved"] == 1
