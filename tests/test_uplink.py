"""Upload links: a lab not on Urban Health uploads a report; nothing is filed until the person accepts it, and a
report printed for someone else (wrong age or sex) is paused for the person to decide."""
import io

from fastapi.testclient import TestClient

import server
from tests.test_people_v2 import person
from api import ai
from tests.aiconsent import ai_yes

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def _reading(name, age, sex):
    return lambda *a, **k: {"engine": "test", "title": "Lipid profile", "date": "2026-11-10", "findings": [{"test": "LDL", "value": "162", "unit": "mg/dL", "flag": "high"}],
                            "patient": {"name": name, "age_years": age, "sex": sex}}


def _lab():
    c = TestClient(server.app)
    c.__enter__()
    return c


def test_link_upload_review_accept_and_security(monkeypatch):
    c = person("Prasanna Kumar", {"sex": "male", "dob": "1989-06-12", "blood": "O+", "phone": "+919876504321"})
    ai_yes(c, signed_in=True)
    link = c.post(f"/api/v2/people/{c.pid}/upload-links", json={"hours": 48, "maxFiles": 2}).json()
    assert link["live"] and len(link["code"]) == 6 and "/u/" in link["url"]
    tok = link["url"].rsplit("/", 1)[1]
    lab = _lab()
    page = lab.get(f"/u/{tok}")
    assert page.status_code == 200 and "Prasanna Kumar" in page.text and "4321" in page.text and "noindex" in page.headers["x-robots-tag"]
    assert "O+" not in page.text                                               # nothing medical on the lab's page
    up = lambda body=PDF, **k: lab.post(f"/u/{tok}/upload", headers={"x-tht": "1"}, files={"file": ("r.pdf", io.BytesIO(body), "application/pdf")},
                              data={"lab": "Apollo Diagnostics", "confirm": "1", **k})
    assert lab.post(f"/u/{tok}/upload", files={"file": ("r.pdf", io.BytesIO(PDF), "application/pdf")}, data={"lab": "x"}).status_code == 403   # no header
    assert up(code="000000").status_code == 403                                 # wrong code counts a try
    monkeypatch.setattr(ai, "analyze", _reading("Prasanna K", 37, "male"))
    r = up(code=link["code"])
    assert r.status_code == 200 and r.json()["left"] == 1, r.text
    # held apart: not in records, waiting in uploads
    assert not [x for x in c.get(f"/api/v2/people/{c.pid}/records").json() if x["kind"] == "report"]
    pend = c.get(f"/api/v2/people/{c.pid}/uploads").json()
    assert len(pend) == 1 and pend[0]["match"]["ok"] and pend[0]["via"]["lab"] == "Apollo Diagnostics"
    assert any(x["who"] == "Apollo Diagnostics" and x["ext"] for x in c.get(f"/api/v2/people/{c.pid}/access-log").json())
    acc = c.post(f"/api/v2/uploads/{pend[0]['id']}/accept").json()
    assert acc["kind"] == "report"
    assert [x for x in c.get(f"/api/v2/people/{c.pid}/records").json() if x["kind"] == "report"]
    # a report for someone else: age 63 vs 37 is paused, then removed
    monkeypatch.setattr(ai, "analyze", _reading("Prasanna K", 63, "male"))
    assert up(code=link["code"]).json().get("dup")                              # the same file again is not stored twice
    assert up(PDF + b"%2\n", code=link["code"]).status_code == 200
    bad = c.get(f"/api/v2/people/{c.pid}/uploads").json()[0]
    assert not bad["match"]["ok"] and bad["match"]["age"] == "differs"
    assert c.post(f"/api/v2/uploads/{bad['id']}/ask").status_code == 200
    assert c.delete(f"/api/v2/uploads/{bad['id']}").status_code == 200 and c.get(f"/api/v2/people/{c.pid}/uploads").json() == []
    # the link is used up; a cancelled link and other families' links are closed
    assert lab.get(f"/u/{tok}").status_code == 410
    l2 = c.post(f"/api/v2/people/{c.pid}/upload-links", json={}).json()
    other = person("Ravi")
    assert other.delete(f"/api/v2/upload-links/{l2['id']}").status_code in (403, 404)
    assert c.delete(f"/api/v2/upload-links/{l2['id']}").status_code == 200
    assert lab.get("/u/" + l2["url"].rsplit("/", 1)[1]).status_code == 404
    assert lab.get("/u/not-a-real-token-xxxxxxxx").status_code == 404


def test_code_locks_after_five():
    c = person("Meena", {"sex": "female", "dob": "1990-01-01"})
    link = c.post(f"/api/v2/people/{c.pid}/upload-links", json={}).json()
    tok, lab = link["url"].rsplit("/", 1)[1], _lab()
    for _ in range(5):
        lab.post(f"/u/{tok}/upload", headers={"x-tht": "1"}, files={"file": ("r.pdf", io.BytesIO(PDF), "application/pdf")}, data={"lab": "Some Lab", "confirm": "1", "code": "111111"})
    assert lab.get(f"/u/{tok}").status_code == 423


def test_delete_with_48_hours_notice():
    from api.db import SessionLocal
    from api.models import Setting, User
    from api import people
    c = person("Lakshmi", {"sex": "female", "dob": "1980-02-02"})
    r = c.post("/api/v1/auth/account/delete", json={"confirm": "DELETE", "later": True}).json()
    assert r["scheduled"] > 0 and c.get("/api/v1/auth/account/delete").json()["at"] == r["scheduled"]
    assert c.post("/api/v1/auth/account/delete/cancel").json() == {"at": None}
    c.post("/api/v1/auth/account/delete", json={"confirm": "DELETE", "later": True})
    with SessionLocal() as db:
        s = db.get(Setting, "erase:" + c.uid)
        s.value = {"at": 1}
        db.commit()
        assert people.erase_due(db) == 1
        assert db.get(User, c.uid) is None


def test_insurance_terms_and_claims(monkeypatch):
    c = person("Ravi", {"sex": "male", "dob": "1985-01-01"})
    card = c.post("/api/v2/schemes/cards", json={"scheme": "private", "number": "P/2116/0042731", "insurer": "Star Health", "plan": "Family Floater", "sumInsured": 1000000, "members": [c.pid]}).json()
    cid = card["id"]
    assert card["left"] == 1000000 and card["used"] == 0
    c.post(f"/api/v2/schemes/cards/{cid}/file/doc", files={"file": ("p.pdf", io.BytesIO(PDF), "application/pdf")})
    monkeypatch.setattr(ai, "analyze_policy", lambda *a, **k: {"readable": True, "room_rent": "1% of sum insured per day", "copay": "none", "waiting_ped_months": 36,
                                                               "no_claim_bonus": "10% per claim-free year", "valid_from": "2026-01-01", "tpa_phone": "1800 425 2255"})
    t = c.post(f"/api/v2/schemes/cards/{cid}/read-policy").json()
    assert t["terms"]["room_rent"].startswith("1%") and t["terms"]["waiting_ped_months"] == 36 and t["help"] == "18004252255"
    cl = c.post(f"/api/v2/schemes/cards/{cid}/claims", json={"hospital": "Kauvery", "amount": 180000, "date": "2026-11-02", "status": "submitted"}).json()["claims"][0]
    after = c.put(f"/api/v2/schemes/cards/{cid}/claims/{cl['id']}", json={"hospital": "Kauvery", "amount": 180000, "approved": 160000, "date": "2026-11-02", "status": "approved"}).json()
    assert after["used"] == 160000 and after["left"] == 840000 and [s["s"] for s in after["claims"][0]["steps"]] == ["submitted", "approved"]
    assert c.delete(f"/api/v2/schemes/cards/{cid}/claims/{cl['id']}").json()["claims"] == []
    assert person("Other").post(f"/api/v2/schemes/cards/{cid}/claims", json={"hospital": "X Hospital"}).status_code == 404


def test_admin_privacy_services_messaging_and_inbox(monkeypatch):
    from api.db import SessionLocal
    from api.models import Admin, Setting
    from api.security import hash_pw
    import uuid
    em = f"dp{uuid.uuid4().hex[:6]}@x.in"
    with SessionLocal() as db:
        if not db.query(Admin).filter(__import__("api.models", fromlist=["Admin"]).Admin.email_ix == __import__("api.fieldcrypt", fromlist=["email_key"]).email_key(em)).first():
            db.add(Admin(email=em, pw_hash=hash_pw("Passw0rd-long-1"), role="owner"))
        s = db.get(Setting, "services")
        if s:
            db.delete(s)
        db.commit()
    a = _lab()
    H = {"x-tht": "1"}
    r = a.post("/api/admin/login", json={"email": em, "password": "Passw0rd-long-1"}, headers=H)
    if r.status_code == 428:                                   # a known admin on a new device confirms with a code
        r = a.post("/api/admin/login", json={"email": em, "password": "Passw0rd-long-1", "code": r.json()["detail"]["demo"]}, headers=H)
    assert r.status_code == 200, r.text
    from api.models import Store
    with SessionLocal() as db:                                  # medicine needs a live, verified pharmacy first
        for x in db.query(Store).filter(Store.kind == "pharmacy").all():
            x.verified = False
        db.commit()
    assert a.get("/api/v2/services").json()["medicine"] is False                                 # never set, no pharmacy: closed
    assert a.put("/api/admin/services/medicine", json={"on": True}, headers=H).status_code == 409   # cannot switch on without one
    with SessionLocal() as db:
        db.add(Store(name="Live Pharmacy", kind="pharmacy", city="Chennai", lat=13.08, lng=80.27, active=True, verified=True))
        db.commit()
    assert a.get("/api/v2/services").json()["medicine"] is True                                  # never set, a pharmacy is live: on
    assert a.put("/api/admin/services/medicine", json={"on": True, "cities": ["chennai"]}, headers=H).json()["medicine"]["cities"] == ["Chennai"]
    assert a.get("/api/v2/services?city=Chennai").json()["medicine"] and not a.get("/api/v2/services?city=Pune").json()["medicine"]
    assert a.put("/api/admin/services/insurance", json={"on": False}, headers=H).status_code == 200
    assert a.get("/api/v2/services").json()["insurance"] is False
    b = a.post("/api/admin/breaches", json={"title": "Report shared with wrong family", "affected": 1}, headers=H).json()
    assert a.put(f"/api/admin/breaches/{b['id']}", json={"title": "x", "boardNotified": 1}, headers=H).json()["boardNotified"] == 1
    assert a.get("/api/admin/privacy").json()["breaches"][0]["boardDue"] > 0
    assert a.put("/api/admin/messaging/dlt", json={"entity": "12ab"}, headers=H).status_code == 400
    assert a.put("/api/admin/messaging/dlt", json={"entity": "1101567890000012345", "header": "urbhlt", "templates": {"otp": "1107-1234"}}, headers=H).json()["header"] == "URBHLT"
    assert "sms" in a.get("/api/admin/messaging").json()
    # a paused upload reaches the inbox without its results
    c = person("Kumar", {"sex": "male", "dob": "1990-05-05"})
    ai_yes(c, signed_in=True)
    tok = c.post(f"/api/v2/people/{c.pid}/upload-links", json={"code": False}).json()["url"].rsplit("/", 1)[1]
    monkeypatch.setattr(ai, "analyze", _reading("Kumar", 70, "male"))
    _lab().post(f"/u/{tok}/upload", headers=H, files={"file": ("r.pdf", io.BytesIO(PDF), "application/pdf")}, data={"lab": "City Lab", "confirm": "1", "phone": "9000000000"})
    rr = a.get("/api/admin/uploads-inbox")
    assert rr.status_code == 200, rr.text
    rows = rr.json()["rows"]
    row = next(r for r in rows if r["lab"] == "City Lab")
    assert row["flags"] == ["age"] and "findings" not in row and "LDL" not in str(row)
    assert a.post(f"/api/admin/uploads-inbox/{row['id']}", json={"note": "Lab confirmed it was another patient."}, headers=H).json()["ok"]
    with SessionLocal() as db:                                                                    # leave services as they were for other tests
        s = db.get(Setting, "services")
        if s:
            db.delete(s)
            db.commit()


def test_report_date_and_duplicates(monkeypatch):
    from api import ai
    from api.people import date_from_text, norm_date
    assert norm_date("10/11/2026") == "2026-11-10" and norm_date("10-Nov-2026 09:12") == "2026-11-10" and norm_date("2099-01-01") == ""
    assert date_from_text("Reg Date: 09/11/2026\nCollected On : 10-Nov-2026 08:10\nReported: 11/11/2026") == "2026-11-10"
    c = person("Dup")
    ai_yes(c, signed_in=True)
    read = {"title": "CBC", "date": "02/10/2026", "findings": [{"test": "Hb", "value": "13", "unit": "g/dL"}, {"test": "WBC", "value": "7000"}],
            "patient": {}, "engine": "test"}
    monkeypatch.setattr(ai, "analyze", lambda *a, **k: dict(read))
    r = c.post(f"/api/v2/people/{c.pid}/reports", headers={"x-tht": "1"}, files={"file": ("cbc.pdf", io.BytesIO(PDF), "application/pdf")}, data={"read": "1"})
    assert r.status_code == 200 and r.json()["day"] == "2026-10-02", r.text           # filed under the date on the report
    again = c.post(f"/api/v2/people/{c.pid}/reports", headers={"x-tht": "1"}, files={"file": ("cbc.pdf", io.BytesIO(PDF), "application/pdf")}, data={"read": "1"})
    assert again.status_code == 409 and "2 Oct 2026" in again.json()["detail"]
    photo = c.post(f"/api/v2/people/{c.pid}/reports", headers={"x-tht": "1"}, files={"file": ("cbc2.pdf", io.BytesIO(PDF + b"%x\n"), "application/pdf")}, data={"read": "1"})
    assert photo.status_code == 409                                                     # same date, same values: a copy
    forced = c.post(f"/api/v2/people/{c.pid}/reports", headers={"x-tht": "1"}, files={"file": ("cbc2.pdf", io.BytesIO(PDF + b"%x\n"), "application/pdf")}, data={"read": "1", "force": "1"})
    assert forced.status_code == 200


def test_permissions_recorded_and_changeable():
    c = person("Perm")
    s = c.get("/api/v2/permissions").json()
    assert not s["asked"] and s["items"]["emergency_location"] is None
    s = c.put("/api/v2/permissions", json={"items": {"emergency_location": True, "reminders": False}, "via": "signup"}).json()
    assert s["asked"] and s["items"]["emergency_location"]["granted"] and not s["items"]["reminders"]["granted"]
    s = c.put("/api/v2/permissions", json={"items": {"emergency_location": True}, "via": "settings"}).json()
    assert len(s["history"]) == 2                                   # no change, no new row
    s = c.put("/api/v2/permissions", json={"items": {"emergency_location": False}, "via": "settings"}).json()
    assert not s["items"]["emergency_location"]["granted"] and s["history"][0]["via"] == "settings" and len(s["history"]) == 3
    assert c.put("/api/v2/permissions", json={"items": {"sell_data": True}}).status_code == 400
