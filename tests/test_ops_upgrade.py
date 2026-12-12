"""Technicians' and riders' day route (privacy, idempotent offline taps, riders), the admin business dashboard and
the partner approval queue. Run: python -m pytest -q tests/test_ops_upgrade.py"""
import os
import time
import uuid

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_ops_upgrade.db"

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
from api.db import Base, engine, session  # noqa: E402
from api.models import (Admin, Appointment, Household, Order, PartnerApplication, PartnerUser, Store,  # noqa: E402
                        VerifyDecision, now)
from api.security import hash_pw  # noqa: E402

H = {"x-tht": "1"}
PW = "Zq!8vB#2mLp@9xT"
Base.metadata.create_all(engine)


def _tag():
    return uuid.uuid4().hex[:8]


def _phone():
    return "9" + str(int(uuid.uuid4().int % 10 ** 9)).zfill(9)


def _house() -> str:
    with session() as db:
        h = Household(key=uuid.uuid4().hex, name="Meera")
        db.add(h)
        db.flush()
        return h.id


def _client(path: str, email: str, password: str = PW):
    c = TestClient(server.app)
    c.__enter__()
    r = c.post(path, headers=H, json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    c.headers.update(H)
    return c


def _slot(days: int) -> str:
    """A slot in the app's own format ('Wed 11 Nov · 7:00 AM'), so many days from today (IST)."""
    t = time.gmtime(time.time() + 19800 + days * 86400)
    return time.strftime("%a %d %b", t).replace(" 0", " ") + " · 7:00 AM"


def lab_with_tech():
    tag = _tag()
    with session() as db:
        s = Store(kind="lab", name=f"Lucid {tag}", city="Chennai", lat=13.04, lng=80.23, active=True, verified=True)
        db.add(s)
        db.flush()
        t = PartnerUser(store_id=s.id, email=f"t{tag}@lab.test", name="Ravi K", phone=_phone(), role="tech", pw_hash=hash_pw(PW), active=True, must_change=False)
        db.add(t)
        db.flush()
        return s.id, t.id, t.email


def job(store_id, tech_id, slot, status="assigned", code="4321"):
    hid = _house()
    with session() as db:
        o = Order(household_id=hid, store_id=store_id, kind="lab", status=status, agent_id=tech_id, door_code=code,
                  items=[{"code": "LIPID", "name": "Lipid profile", "price": 650}], total=650, member="Meera Iyer", slot=slot,
                  addr={"line1": "12 Ranga Rd", "area": "Mylapore", "city": "Chennai", "pin": "600004", "phone": "9876500022", "lat": 13.0339, "lng": 80.2619},
                  address="12 Ranga Rd, Mylapore, Chennai", created=now())
        db.add(o)
        db.flush()
        return o.id


# ---------------------------------------------------------------- technicians
def test_a_visit_on_a_later_day_shows_only_the_area_and_a_masked_phone():
    sid, tid, email = lab_with_tech()
    later = job(sid, tid, _slot(2))
    today = job(sid, tid, _slot(0))
    tech = _client("/api/partner/login", email)
    js = {j["id"]: j for j in tech.get("/api/partner/tech/jobs").json()["jobs"]}
    assert js[later]["addrHidden"] is True and js[later]["day"] == "later"
    assert "12 Ranga" not in js[later]["address"] and "Mylapore" in js[later]["address"]
    assert js[later]["phone"] == "" and js[later]["phoneMasked"].endswith("0022")
    assert round(js[later]["lat"], 2) == js[later]["lat"]                     # about a kilometre, never the door
    assert js[today]["addrHidden"] is False and "12 Ranga" in js[today]["address"] and js[today]["phone"] == "9876500022"
    assert js[today]["day"] == "today" and js[today]["slotAt"]


def test_a_tap_sent_twice_from_the_outbox_is_applied_once():
    sid, tid, email = lab_with_tech()
    oid = job(sid, tid, _slot(0))
    tech = _client("/api/partner/login", email)
    r1 = tech.post(f"/api/partner/tech/jobs/{oid}/start", json={"op": "c1abc", "at": now() - 600})
    assert r1.status_code == 200 and r1.json()["status"] == "en_route" and "c1abc" in r1.json()["ops"]
    assert tech.post(f"/api/partner/tech/jobs/{oid}/arrived", json={"op": "c2abc"}).json()["status"] == "arrived"
    # the first tap arrives again (a retry after a timeout): it is old news, not an error, and not applied twice
    again = tech.post(f"/api/partner/tech/jobs/{oid}/start", json={"op": "c1abc"})
    assert again.status_code == 200 and again.json()["replayed"] is True and again.json()["status"] == "arrived"
    late = tech.post(f"/api/partner/tech/jobs/{oid}/start", json={"op": "c9new"})
    assert late.status_code == 200 and late.json().get("stale") is True
    with session() as db:
        tl = db.get(Order, oid).timeline
        assert [x["s"] for x in tl].count("en_route") == 1
        assert next(x for x in tl if x["s"] == "en_route")["tapped"] <= now() - 590     # when it happened at the door
    # collected with the right code, then the same tap again
    r = tech.post(f"/api/partner/tech/jobs/{oid}/collected", json={"op": "c3abc", "code": "4321", "sample": "RT1"})
    assert r.status_code == 200 and r.json()["status"] == "collected"
    assert tech.post(f"/api/partner/tech/jobs/{oid}/collected", json={"op": "c3abc", "code": "0000"}).json()["replayed"] is True


def test_reached_from_assigned_walks_through_on_the_way_and_a_wrong_code_is_refused():
    sid, tid, email = lab_with_tech()
    oid = job(sid, tid, _slot(0))
    tech = _client("/api/partner/login", email)
    assert tech.post(f"/api/partner/tech/jobs/{oid}/arrived", json={"op": "x1"}).json()["status"] == "arrived"
    with session() as db:
        assert [x["s"] for x in db.get(Order, oid).timeline][-2:] == ["en_route", "arrived"]
    bad = tech.post(f"/api/partner/tech/jobs/{oid}/collected", json={"op": "x2", "code": "1111"})
    assert bad.status_code == 400 and "code" in bad.json()["detail"]


def test_a_cancelled_visit_answers_clearly_to_a_queued_tap():
    sid, tid, email = lab_with_tech()
    oid = job(sid, tid, _slot(0))
    with session() as db:
        db.get(Order, oid).status = "cancelled"
    tech = _client("/api/partner/login", email)
    r = tech.post(f"/api/partner/tech/jobs/{oid}/start", json={"op": "q1"})
    assert r.status_code == 409 and "cancelled" in r.json()["detail"]


def test_the_app_has_a_service_worker_that_never_keeps_api_answers():
    c = TestClient(server.app)
    r = c.get("/tech/sw.js")
    assert r.status_code == 200 and r.headers["service-worker-allowed"] == "/tech"
    assert 'url.pathname.startsWith("/api/")) return' in r.text
    page = c.get("/tech").text
    assert 'register("/tech/sw.js"' in page and "uh-collect-outbox:" in page and "waiting to send" in page


# ---------------------------------------------------------------- riders
def pharmacy_with_riders():
    tag = _tag()
    hid = _house()
    with session() as db:
        s = Store(kind="pharmacy", name=f"Apollo {tag}", city="Chennai", lat=13.05, lng=80.25, active=True, verified=True)
        db.add(s)
        db.flush()
        a = PartnerUser(store_id=s.id, email=f"r1{tag}@ph.test", name="Prakash D", phone=_phone(), role="delivery", pw_hash=hash_pw(PW), active=True, must_change=False)
        b = PartnerUser(store_id=s.id, email=f"r2{tag}@ph.test", name="Arun S", phone=_phone(), role="delivery", pw_hash=hash_pw(PW), active=True, must_change=False)
        db.add_all([a, b])
        db.flush()
        o = Order(household_id=hid, store_id=s.id, kind="medicine", status="packing", door_code="2468", payment="cod", total=420,
                  items=[{"sku": "para500", "name": "Paracetamol 500", "qty": 2, "price": 30}], member="Kavya",
                  addr={"line1": "4 Beach Rd", "area": "Besant Nagar", "city": "Chennai", "pin": "600090", "phone": "9876511122", "lat": 13.0, "lng": 80.27},
                  address="4 Beach Rd, Besant Nagar", created=now())
        db.add(o)
        db.flush()
        return s.id, a.email, b.email, o.id


def test_a_rider_takes_a_packed_bag_reaches_and_delivers_against_the_code():
    sid, r1, r2, oid = pharmacy_with_riders()
    rider = _client("/api/partner/login", r1)
    other = _client("/api/partner/login", r2)
    d = rider.get("/api/partner/tech/jobs").json()
    assert d["mode"] == "rider"
    j = next(x for x in d["jobs"] if x["id"] == oid)
    assert j["kind"] == "medicine" and j["cod"] is True and j["total"] == 420 and j["pickup"]["name"].startswith("Apollo")
    assert rider.post(f"/api/partner/tech/jobs/{oid}/ping", json={"lat": 13.05, "lng": 80.25}).json()["tracking"] is False
    assert rider.post(f"/api/partner/tech/jobs/{oid}/start", json={"op": "r1"}).json()["status"] == "out"
    # the bag is now this rider's: the other rider neither sees it nor can touch it
    assert all(x["id"] != oid for x in other.get("/api/partner/tech/jobs").json()["jobs"])
    assert other.post(f"/api/partner/tech/jobs/{oid}/delivered", json={"code": "2468"}).status_code == 403
    assert rider.post(f"/api/partner/tech/jobs/{oid}/ping", json={"lat": 13.03, "lng": 80.26}).json()["tracking"] is True
    rr = rider.post(f"/api/partner/tech/jobs/{oid}/arrived", json={"op": "r2"}).json()
    assert rr["status"] == "out" and rr["arrivedAt"]
    assert rider.post(f"/api/partner/tech/jobs/{oid}/delivered", json={"op": "r3", "code": "1111"}).status_code == 400
    ok = rider.post(f"/api/partner/tech/jobs/{oid}/delivered", json={"op": "r4", "code": "2468"})
    assert ok.status_code == 200 and ok.json()["status"] == "delivered"
    assert rider.post(f"/api/partner/tech/jobs/{oid}/delivered", json={"op": "r4", "code": "0"}).json()["replayed"] is True
    assert rider.post(f"/api/partner/tech/jobs/{oid}/ping", json={"lat": 13.0, "lng": 80.27}).json()["tracking"] is False
    d = rider.get("/api/partner/tech/jobs").json()
    assert d["today"]["done"] == 1 and d["today"]["cash"] == 420


def test_a_lab_technician_cannot_reach_a_pharmacy_bag():
    _, _, _, oid = pharmacy_with_riders()
    _, _, email = lab_with_tech()
    tech = _client("/api/partner/login", email)
    assert tech.post(f"/api/partner/tech/jobs/{oid}/start", json={}).status_code == 404


# ---------------------------------------------------------------- admin
def admin(role="owner"):
    tag = _tag()
    with session() as db:
        db.add(Admin(email=f"a{tag}@urbanhealth.in", pw_hash=hash_pw("Passw0rd-long-1"), role=role))
    return _client("/api/admin/login", f"a{tag}@urbanhealth.in", "Passw0rd-long-1")


def test_business_dashboard_counts_real_rows_and_exports_csv():
    a = admin()
    before = a.get("/api/admin/business?range=today").json()
    sid, tid, _ = lab_with_tech()
    with session() as db:
        h = Household(key=uuid.uuid4().hex, name="New fam")
        db.add(h)
        db.flush()
        t0 = now() - 60
        db.add(Order(household_id=h.id, store_id=sid, kind="lab", status="ready", total=900, created=t0, accepted_at=t0 + 120,
                     timeline=[{"s": "confirmed", "t": t0 + 120}, {"s": "collected", "t": t0 + 600}, {"s": "ready", "t": t0 + 600 + 7200}]))
        db.add(Order(household_id=h.id, store_id=sid, kind="lab", status="cancelled", total=300, created=t0,
                     timeline=[{"s": "cancelled", "t": t0 + 30}]))
    d = a.get("/api/admin/business?range=today").json()
    assert d["signups"]["families"] == before["signups"]["families"] + 1
    assert d["orders"]["lab"]["done"] == before["orders"]["lab"]["done"] + 1
    assert d["orders"]["lab"]["cancelled"] == before["orders"]["lab"]["cancelled"] + 1
    assert d["money"]["gmvOrders"] == before["money"]["gmvOrders"] + 900
    assert d["cancellations"]["byFamily"] >= 1 and d["speed"]["reportHours"]["n"] >= 1
    assert d["funnel"]["steps"][0]["name"] == "Joined" and d["funnel"]["steps"][2]["n"] >= 1
    assert any(x["metric"] for x in d["notTracked"]) and d["active"]["familiesSeen"] is not None
    w = a.get("/api/admin/business?range=30d").json()
    assert len(w["series"]) == 30 and w["bucket"] == "day"
    c = a.get("/api/admin/business?range=custom&frm=2026-01-01&to=2026-06-30")
    assert c.status_code == 200 and c.json()["bucket"] == "week" and c.json()["active"]["familiesSeen"] is None
    assert a.get("/api/admin/business?range=custom&frm=2026-06-30&to=2026-01-01").status_code == 400
    csv_ = a.get("/api/admin/business?range=7d&format=csv")
    assert csv_.status_code == 200 and csv_.headers["content-type"].startswith("text/csv")
    assert "not tracked yet" in csv_.text and "families" in csv_.text


def test_business_and_verification_are_for_admins_only():
    c = TestClient(server.app)
    assert c.get("/api/admin/business", headers=H).status_code == 401
    assert c.get("/api/admin/verify", headers=H).status_code == 401
    content = admin("content")
    assert content.get("/api/admin/business").status_code == 403
    assert content.get("/api/admin/verify").status_code == 403
    sid, _, email = lab_with_tech()
    tech = _client("/api/partner/login", email)
    assert tech.get("/api/admin/verify").status_code == 401


def _pending_store():
    tag = _tag()
    with session() as db:
        s = Store(kind="pharmacy", name=f"Medplus {tag}", city="Chennai", area="Adyar", lat=13.0, lng=80.25, active=True, verified=False,
                  address="1 LB Rd", pin="600020", phone="04412345678", owner_email=f"o{tag}@ph.test", licence="TN-01-20B-12345", gstin="33AABCU9603R1ZM",
                  profile={"licenceExpiry": "2030-01-01"}, photos=[])
        db.add(s)
        db.flush()
        db.add(PartnerUser(store_id=s.id, email=f"o{tag}@ph.test", name="Owner", role="owner", pw_hash=hash_pw(PW), active=True, must_change=False))
        return s.id


def test_the_queue_lists_waiting_partners_and_a_rejection_needs_a_reason(monkeypatch):
    sent = []
    from api import messaging
    monkeypatch.setattr(messaging, "mail", lambda to, subj, text, html="": sent.append((to, subj, text)) or True)
    sid = _pending_store()
    a = admin("ops")
    q = a.get("/api/admin/verify").json()
    row = next(x for x in q["rows"] if x["subject"] == f"store:{sid}")
    assert row["type"] == "store" and row["state"] == "new"
    d = a.get(f"/api/admin/verify/store:{sid}").json()
    assert any(x["label"].startswith("Drug licence") and x["value"] == "TN-01-20B-12345" for x in d["docs"])
    assert d["canApprove"] is True and len(d["manual"]) == 3
    # more information: the partner is told, word for word, and it moves to "waiting on partner"
    assert a.post(f"/api/admin/verify/store:{sid}/decide", json={"decision": "info", "reason": ""}).status_code == 400
    r = a.post(f"/api/admin/verify/store:{sid}/decide", json={"decision": "info", "reason": "Please upload a clear photo of the drug licence."})
    assert r.status_code == 200 and r.json()["state"] == "info"
    assert any("clear photo of the drug licence" in t for _, _, t in sent)
    assert any(x["subject"] == f"store:{sid}" for x in a.get("/api/admin/verify?tab=info").json()["rows"])
    # approve needs every check ticked
    bad = a.post(f"/api/admin/verify/store:{sid}/decide", json={"decision": "approve", "checked": ["register"]})
    assert bad.status_code == 400 and "Tick every check" in bad.json()["detail"]
    ok = a.post(f"/api/admin/verify/store:{sid}/decide", json={"decision": "approve", "checked": ["register", "match", "photos"]})
    assert ok.status_code == 200 and ok.json()["state"] == "approved"
    with session() as db:
        s = db.get(Store, sid)
        assert s.verified is True and s.profile["review"]["state"] == "approved"
        ds = db.query(VerifyDecision).filter_by(subject=f"store:{sid}").all()
        assert [x.decision for x in ds] == ["info", "approve"] and ds[-1].checks == ["register", "match", "photos"]
    assert all(x["subject"] != f"store:{sid}" for x in a.get("/api/admin/verify").json()["rows"])
    hist = a.get(f"/api/admin/verify/store:{sid}").json()["history"]
    assert hist[0]["what"] == "approve" and hist[0]["who"].endswith("@urbanhealth.in")
    assert any(h["subject"] == f"store:{sid}" for h in a.get("/api/admin/verify?tab=history").json()["history"])


def test_rejecting_a_store_pauses_it_and_sends_the_reason(monkeypatch):
    sent = []
    from api import messaging
    monkeypatch.setattr(messaging, "mail", lambda to, subj, text, html="": sent.append((to, subj, text)) or True)
    sid = _pending_store()
    a = admin()
    r = a.post(f"/api/admin/verify/store:{sid}/decide", json={"decision": "reject", "reason": "The licence number is not on the drug controller's register."})
    assert r.status_code == 200 and r.json()["emailed"] >= 1
    assert any("not on the drug controller" in t for _, _, t in sent)
    with session() as db:
        s = db.get(Store, sid)
        assert s.active is False and s.verified is False and s.profile["review"]["state"] == "rejected"


def test_a_doctor_needs_two_different_admins_and_a_new_certificate_reopens_a_rejection(monkeypatch):
    from api import messaging
    monkeypatch.setattr(messaging, "mail", lambda *a, **k: True)
    tag = _tag()
    with session() as db:
        s = Store(kind="hospital", name=f"Kauvery {tag}", city="Chennai", lat=13.0, lng=80.2, active=True, verified=True)
        db.add(s)
        db.flush()
        from api.models import StoredFile
        u = PartnerUser(store_id=s.id, email=f"d{tag}@h.test", name="Dr Anu", role="doctor", reg_no="TNMC 12345", reg_doc="reg_x", reg_expiry="2031-01-01",
                        pw_hash=hash_pw(PW), active=True, must_change=False)
        db.add(u)
        db.flush()
        uid = u.id
        db.add(StoredFile(household_id="pcred_" + s.id, file_id="reg_x", mime="application/pdf", name="registration", size=4, blob=b"%PDF"))
    a1, a2 = admin(), admin("ops")
    all3 = ["register", "name", "doc"]
    d = a1.get(f"/api/admin/verify/user:{uid}").json()
    assert d["files"][0]["url"].endswith(f"/users/{uid}/certificate") and d["canApprove"] is True
    r1 = a1.post(f"/api/admin/verify/user:{uid}/decide", json={"decision": "approve", "checked": all3}).json()
    assert r1["state"] == "second"
    assert a1.get(f"/api/admin/verify/user:{uid}").json()["canApprove"] is False          # not the same admin twice
    assert a1.post(f"/api/admin/verify/user:{uid}/decide", json={"decision": "approve", "checked": all3}).status_code == 409
    q = a2.get("/api/admin/verify").json()["rows"]
    assert next(x for x in q if x["subject"] == f"user:{uid}")["state"] == "second"
    r2 = a2.post(f"/api/admin/verify/user:{uid}/decide", json={"decision": "approve", "checked": all3}).json()
    assert r2["state"] == "approved"
    with session() as db:
        assert db.get(PartnerUser, uid).verified is True
        # withdrawn later and rejected: it waits in "rejected" until the doctor sends a new certificate
        db.get(PartnerUser, uid).verified = False
        db.get(PartnerUser, uid).verify_by = ""
    a1.post(f"/api/admin/verify/user:{uid}/decide", json={"decision": "reject", "reason": "Certificate is for a different name."})
    assert any(x["subject"] == f"user:{uid}" for x in a1.get("/api/admin/verify?tab=rejected").json()["rows"])
    with session() as db:
        db.add(VerifyDecision(subject=f"user:{uid}", name="Dr Anu", decision="resubmitted", by="partner:" + uid))
    assert next(x for x in a1.get("/api/admin/verify").json()["rows"] if x["subject"] == f"user:{uid}")["state"] == "new"


def test_an_application_is_approved_into_a_store_from_the_queue():
    tag = _tag()
    with session() as db:
        ap = PartnerApplication(kind="lab", name=f"Vijaya {tag}", contact="Ram", email=f"ap{tag}@lab.test", phone="9876543210", city="Chennai",
                                licence="NABL-MC-1234", gstin="", status="new", lat=None, lng=None)
        db.add(ap)
        db.flush()
        aid = ap.id
    a = admin()
    d = a.get(f"/api/admin/verify/app:{aid}").json()
    assert d["canApprove"] is False and not next(c for c in d["auto"] if c["key"] == "pin")["ok"]
    r = a.post(f"/api/admin/verify/app:{aid}/decide", json={"decision": "approve", "checked": ["register", "contact"], "lat": 13.01, "lng": 80.22})
    assert r.status_code == 200, r.text
    assert r.json()["storeId"] and r.json()["tempPassword"]
    with session() as db:
        assert db.get(PartnerApplication, aid).status == "approved"
        assert db.get(Store, r.json()["storeId"]).verified is True


def test_admin_has_the_business_and_verification_pages():
    from pathlib import Path
    A = (Path(__file__).resolve().parent.parent / "admin" / "index.html").read_text()
    assert "VIEWS.business=async" in A and "VIEWS.verify=async" in A
    assert "['business','Business']" in A and "['verify','Verification']" in A
    assert "format=csv" in A and "Not tracked yet" in A and "<svg class=\"bzc\"" in A
    assert "cdn" not in A[A.index("VIEWS.business=async"):A.index("addEventListener('hashchange'")].lower()
