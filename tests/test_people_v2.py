"""Phase 0 per-person records: the server, not the app, decides who sees what."""
import os
import uuid

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_people_v2.db"

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402

H = {"x-tht": "1"}
PROFILE = {"dob": "1992-03-12", "sex": "male", "blood": "B+", "height": "174", "weight": "72", "allergies": "Penicillin"}


def person(name, profile=None):
    c = TestClient(server.app)
    c.__enter__()
    c.headers.update(H)
    u = uuid.uuid4().hex[:8]
    r = c.post("/api/v1/auth/signup/start", json={"name": name, "email": f"{u}@example.com", "phone": "9" + str(uuid.uuid4().int)[-9:].zfill(9), "password": "Zq!8vB#2mLp@9xT", "terms": True})
    assert r.status_code == 200, r.text
    r = c.post("/api/v1/auth/signup/verify", json={"flow": r.json()["flow"], "code": r.json()["demo"]})
    assert r.status_code == 200, r.text
    me = c.post("/api/v2/people", json={"name": name, "profile": profile or PROFILE}).json()
    c.pid = me["id"]
    c.uid = c.get("/api/v2/me").json()["user"]["id"]
    c.email = f"{u}@example.com"
    return c


def family():
    """Prasanna owns the household; Sita joins by invite; Amma is Prasanna's dependent."""
    pr = person("Prasanna")
    si = person("Sita", {**PROFILE, "sex": "female", "dob": "1995-07-04", "blood": "A+", "allergies": "None"})
    link = pr.post("/api/v2/household/invite", json={"contact": si.email, "relation": "Wife"}).json()["link"]
    assert si.post("/api/v2/household/join", json={"token": link.rsplit("/", 1)[1]}).status_code == 200
    amma = pr.post("/api/v2/people", json={"name": "Amma", "dependent": True, "profile": {"sex": "female", "dob": "1964-01-01", "blood": "O+"}}).json()
    return pr, si, amma["id"]


def test_requires_sign_in():
    c = TestClient(server.app)
    c.__enter__()
    assert c.get("/api/v2/me").status_code == 401


def test_csrf_header_required():
    c = person("Csrf")
    del c.headers["x-tht"]
    assert c.post("/api/v2/people", json={"name": "X", "dependent": True}).status_code == 403


def test_medical_id_visible_but_profile_private_by_default():
    pr, si, _ = family()
    p = pr.get(f"/api/v2/people/{si.pid}").json()
    assert p["access"] == "medid"
    assert p["medicalId"]["blood"] == "A+"
    assert "profile" not in p
    assert pr.get(f"/api/v2/people/{si.pid}/records?kind=report").status_code == 403


def test_sharing_levels_gate_records():
    pr, si, _ = family()
    si.post(f"/api/v2/people/{si.pid}/records", json={"kind": "report", "data": {"title": "CBC"}})
    si.post(f"/api/v2/people/{si.pid}/records", json={"kind": "med", "data": {"name": "Iron"}})
    assert si.put(f"/api/v2/people/{si.pid}/sharing", json={"user_id": pr.uid, "level": "summary"}).status_code == 200
    kinds = {x["kind"] for x in pr.get(f"/api/v2/people/{si.pid}/records").json()}
    assert kinds == {"report"}                     # summary: reports yes, medicines no
    si.put(f"/api/v2/people/{si.pid}/sharing", json={"user_id": pr.uid, "level": "all"})
    kinds = {x["kind"] for x in pr.get(f"/api/v2/people/{si.pid}/records").json()}
    assert kinds == {"report", "med"}


def test_womens_health_never_leaks_without_its_switch():
    pr, si, _ = family()
    si.post(f"/api/v2/people/{si.pid}/records", json={"kind": "preg", "data": {"stage": "pregnant", "lmp": "2026-05-05"}})
    si.post(f"/api/v2/people/{si.pid}/records", json={"kind": "kick", "data": {"count": 10, "minutes": 38}, "day": "2026-11-09"})
    si.put(f"/api/v2/people/{si.pid}/sharing", json={"user_id": pr.uid, "level": "all", "womens": False})
    p = pr.get(f"/api/v2/people/{si.pid}").json()
    assert "pregnancy" not in p and "pregnancy" not in p["medicalId"]
    assert not [x for x in pr.get(f"/api/v2/people/{si.pid}/records").json() if x["kind"] in ("preg", "kick", "cycle")]
    assert pr.get(f"/api/v2/people/{si.pid}/records?kind=preg").status_code == 403
    # her own view always has it, with the week worked out
    own = si.get(f"/api/v2/people/{si.pid}").json()
    assert own["pregnancy"]["stage"] == "pregnant" and own["pregnancy"]["week"] >= 1
    si.put(f"/api/v2/people/{si.pid}/sharing", json={"user_id": pr.uid, "level": "medid", "womens": True})
    assert pr.get(f"/api/v2/people/{si.pid}").json()["pregnancy"]["stage"] == "pregnant"


def test_only_owner_writes_and_reads_are_logged():
    pr, si, _ = family()
    assert pr.put(f"/api/v2/people/{si.pid}", json={"name": "Changed"}).status_code == 403
    assert pr.post(f"/api/v2/people/{si.pid}/records", json={"kind": "report", "data": {}}).status_code == 403
    assert pr.put(f"/api/v2/people/{si.pid}/sharing", json={"user_id": pr.uid, "level": "all"}).status_code == 403
    pr.get(f"/api/v2/people/{si.pid}")
    log = si.get(f"/api/v2/people/{si.pid}/access-log").json()
    assert log and log[0]["who"] == "Prasanna"


def test_dependent_managed_by_guardian():
    pr, si, amma = family()
    assert pr.post(f"/api/v2/people/{amma}/records", json={"kind": "med", "data": {"name": "Metformin 500 mg"}}).status_code == 200
    assert si.get(f"/api/v2/people/{amma}").json()["access"] == "medid"
    assert si.post(f"/api/v2/people/{amma}/records", json={"kind": "med", "data": {"name": "X"}}).status_code == 403
    assert pr.post(f"/api/v2/people/{amma}/guardians", json={"user_id": si.uid}).status_code == 200
    assert si.get(f"/api/v2/people/{amma}").json()["access"] == "guardian"
    assert si.post(f"/api/v2/people/{amma}/records", json={"kind": "dose", "data": {"med": "m"}, "day": "2026-11-09"}).status_code == 200


def test_other_families_cannot_probe():
    pr, si, amma = family()
    stranger = person("Stranger")
    assert stranger.get(f"/api/v2/people/{si.pid}").status_code == 404
    assert stranger.get(f"/api/v2/people/{amma}").status_code == 404


def test_emergency_contact_validation_and_onboarded_flag():
    c = person("Solo")
    assert c.get("/api/v2/me").json()["onboarded"] is False
    assert c.post(f"/api/v2/people/{c.pid}/records", json={"kind": "contact", "data": {"name": "Ravi"}}).status_code == 400
    assert c.post(f"/api/v2/people/{c.pid}/records", json={"kind": "contact", "data": {"name": "Ravi", "phone": "+91 98765 43210", "relation": "Brother", "order": 1}}).status_code == 200
    me = c.get("/api/v2/me").json()
    assert me["onboarded"] is True and me["people"][0]["medicalId"]["contacts"][0]["name"] == "Ravi"


def test_leave_takes_records_and_ends_sharing():
    pr, si, _ = family()
    si.post(f"/api/v2/people/{si.pid}/records", json={"kind": "report", "data": {"title": "CBC"}})
    si.put(f"/api/v2/people/{si.pid}/sharing", json={"user_id": pr.uid, "level": "all"})
    assert si.post("/api/v2/household/leave").status_code == 200
    assert pr.get(f"/api/v2/people/{si.pid}").status_code == 404
    assert [x["title"] for x in si.get(f"/api/v2/people/{si.pid}/records?kind=report").json()] == ["CBC"]


def test_last_guardian_cannot_leave_or_be_removed():
    pr, si, amma = family()
    assert pr.post("/api/v2/household/leave").status_code == 409
    pr.post(f"/api/v2/people/{amma}/guardians", json={"user_id": si.uid})
    assert pr.post("/api/v2/household/leave").status_code == 200
    assert si.get("/api/v2/me").json()["user"]["role"] == "admin"   # ownership passed on


def test_owner_removes_member():
    pr, si, _ = family()
    assert si.post("/api/v2/household/remove", json={"user_id": pr.uid}).status_code == 403
    assert pr.post("/api/v2/household/remove", json={"user_id": si.uid}).status_code == 200
    assert pr.get(f"/api/v2/people/{si.pid}").status_code == 404
    assert si.get(f"/api/v2/people/{si.pid}").status_code == 200


def test_records_encrypted_at_rest():
    c = person("Enc")
    c.post(f"/api/v2/people/{c.pid}/records", json={"kind": "med", "data": {"name": "Secretmedicine"}})
    from api.db import session
    from api.models import HealthRecord, Person
    with session() as db:
        assert all(b"Secretmedicine" not in x.blob for x in db.query(HealthRecord).all())
        assert all(b"Penicillin" not in x.blob for x in db.query(Person).all())


def test_report_upload_stored_and_downloadable():
    c = person("Up")
    r = c.post(f"/api/v2/people/{c.pid}/reports", files={"file": ("cbc.pdf", b"%PDF-1.4 fake", "application/pdf")}, data={"read": "0"})
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    f = c.get(f"/api/v2/records/{rid}/file")
    assert f.status_code == 200 and f.content.startswith(b"%PDF")
    assert c.post(f"/api/v2/people/{c.pid}/reports", files={"file": ("x.exe", b"MZ", "application/octet-stream")}).status_code == 415


def test_v2_reminders_go_to_owner_and_guardians_only(monkeypatch):
    from datetime import datetime
    from api import push as PUSH, reminders
    pr, si, amma = family()
    pr.post(f"/api/v2/people/{amma}/records", json={"kind": "med", "data": {"name": "Metformin", "times": ["08:00"], "active": True}})
    si.post(f"/api/v2/people/{si.pid}/records", json={"kind": "med", "data": {"name": "Iron", "times": ["08:00"], "active": True}})
    from api.db import session
    from api.models import PushSub
    with session() as db:
        db.add(PushSub(user_id=pr.uid, household_id="h", endpoint="https://p/" + pr.uid, sub={"endpoint": "https://p/" + pr.uid}))
        db.add(PushSub(user_id=si.uid, household_id="h", endpoint="https://p/" + si.uid, sub={"endpoint": "https://p/" + si.uid}))
        # who gets which reminder is read from the medicine names, so both turn lock-screen details on
        from api.models import NoticePref
        db.merge(NoticePref(user_id=pr.uid, prefs={"lock": {"details": True}}))
        db.merge(NoticePref(user_id=si.uid, prefs={"lock": {"details": True}}))
    got = []
    monkeypatch.setattr(PUSH, "send", lambda sub, data, ttl=3600: (got.append((sub["endpoint"], data["body"])) or (True, 201, "")))
    with session() as db:
        reminders.tick_people(db, datetime(2026, 11, 10, 8, 5, tzinfo=reminders.IST))
    to_pr = [b for e, b in got if e.endswith(pr.uid)]
    to_si = [b for e, b in got if e.endswith(si.uid)]
    assert "Metformin" in to_pr and "Iron" not in " ".join(to_pr)       # Sita's medicines never reach Prasanna
    assert "Iron" in to_si and "Metformin" not in " ".join(to_si)
    got.clear()
    with session() as db:   # same window again: no repeat
        reminders.tick_people(db, datetime(2026, 11, 10, 8, 10, tzinfo=reminders.IST))
    assert not [g for g in got if "Metformin" in g[1] or "Iron" in g[1]]
    with session() as db:   # leave no test phones subscribed for the tests that run after this one
        db.query(PushSub).filter(PushSub.user_id.in_([pr.uid, si.uid])).delete()


def test_lab_orders_follow_person_privacy():
    pr, si, amma = family()
    key = pr.get("/api/v2/me").json()["hkey"]
    assert key == si.get("/api/v2/me").json()["hkey"]
    from api.db import session
    from api.models import LabTest, Store
    with session() as db:
        lab = Store(kind="lab", name="Test Lab", city="Hyderabad", area="Gachibowli", lat=26.9124, lng=75.7873, home_collection=True, verified=True, active=True)   # its own city, away from other tests' labs
        db.add(lab)
        db.flush()
        db.add(LabTest(store_id=lab.id, code="hba1c", name="HbA1c", price=450, tat_hours=24, fasting=False))
    code = "hba1c"
    q = si.post("/api/v1/labs/quotes", json={"tests": [code], "home": True, "lat": 26.9124, "lng": 75.7873}, headers={"X-DoKKo-Key": key}).json()
    store = next((x for x in q.get("labs", []) if x["lines"] and x["name"] == "Test Lab"), None)
    assert store, "the test database seeds labs; without one this test proves nothing"
    def book(c, who):
        return c.post("/api/v1/orders", json={"store": store["id"], "kind": "lab", "items": [{"code": code}], "memberId": who, "member": "x", "slot": store["slots"][0], "payment": "cod"}, headers={"X-DoKKo-Key": key})
    assert book(pr, si.pid).status_code == 403                # cannot book for an adult who has not shared
    o = book(si, si.pid)
    assert o.status_code == 200, o.text
    assert book(pr, amma).status_code == 200                  # guardian books for a dependent
    mine = [x["id"] for x in pr.get("/api/v1/orders", headers={"X-DoKKo-Key": key}).json()["orders"]]
    assert o.json()["id"] not in mine                         # Sita's booking is hers
    assert pr.get(f"/api/v1/orders/{o.json()['id']}/track", headers={"X-DoKKo-Key": key}).status_code == 404
    assert o.json()["id"] in [x["id"] for x in si.get("/api/v1/orders", headers={"X-DoKKo-Key": key}).json()["orders"]]


def test_inbox_is_per_person_and_per_account(monkeypatch):
    from api import push as PUSH
    from api.db import session
    from api.inbox import notify
    from api.models import PushSub
    pr, si, amma = family()
    hid = pr.get("/api/v2/me").json()["household"]
    with session() as db:
        db.add(PushSub(user_id=pr.uid, household_id=hid, endpoint="https://p/i" + pr.uid, sub={"endpoint": "x"}))
        db.add(PushSub(user_id=si.uid, household_id=hid, endpoint="https://p/i" + si.uid, sub={"endpoint": "y"}))
    pushed = []
    monkeypatch.setattr(PUSH, "ready", lambda: True)
    monkeypatch.setattr(PUSH, "send", lambda sub, data, ttl=3600: (pushed.append((sub["endpoint"], data["title"])) or (True, 201, "")))
    with session() as db:
        notify(db, hid, "order", "Sita's lab test confirmed", member_id=si.pid)
        notify(db, hid, "order", "Amma's medicines delivered", member_id=amma)
    assert [t for e, t in pushed if e == "x"] == ["Amma's medicines delivered"]         # Prasanna: not Sita's
    assert "Sita's lab test confirmed" in [t for e, t in pushed if e == "y"]
    t_pr = [x["title"] for x in pr.get("/api/v2/inbox").json()["items"]]
    assert "Sita's lab test confirmed" not in t_pr and "Amma's medicines delivered" in t_pr
    # sharing change goes to the one person it concerns
    si.put(f"/api/v2/people/{si.pid}/sharing", json={"user_id": pr.uid, "level": "summary"})
    assert any("now shares the summary" in x["title"] for x in pr.get("/api/v2/inbox").json()["items"])
    assert not any("now shares" in x["title"] for x in si.get("/api/v2/inbox").json()["items"])
    # read and clear are per account
    box = pr.get("/api/v2/inbox").json()
    assert box["unread"] >= 2
    assert pr.post("/api/v2/inbox/read", json={"all": True}).status_code == 200
    assert pr.get("/api/v2/inbox").json()["unread"] == 0
    assert si.get("/api/v2/inbox").json()["unread"] >= 1
    nid = pr.get("/api/v2/inbox").json()["items"][0]["id"]
    pr.post("/api/v2/inbox/clear", json={"ids": [nid]})
    assert nid not in [x["id"] for x in pr.get("/api/v2/inbox").json()["items"]]
    # muting a category stops pushes, keeps the inbox; emergencies cannot be muted
    assert pr.put("/api/v2/notify-prefs", json={"key": "orders", "on": False}).status_code == 200
    assert pr.put("/api/v2/notify-prefs", json={"key": "safety", "on": False}).status_code == 400
    pushed.clear()
    with session() as db:
        notify(db, hid, "order", "Amma's test booked", member_id=amma)
    assert not [1 for e, t in pushed if e == "x"]
    assert "Amma's test booked" in [x["title"] for x in pr.get("/api/v2/inbox").json()["items"]]
    with session() as db:
        db.query(PushSub).filter(PushSub.user_id.in_([pr.uid, si.uid])).delete()


def test_delete_account_removes_everything_and_protects_dependents():
    from api.db import session
    from api.models import HealthRecord, Person, StoredFile
    pr, si, amma = family()
    r = si.post(f"/api/v2/people/{si.pid}/reports", files={"file": ("cbc.pdf", b"%PDF-1.4 x", "application/pdf")}, data={"read": "0"})
    assert r.status_code == 200
    assert si.post("/api/v1/auth/account/delete", json={"confirm": "DELETE"}).status_code == 200
    with session() as db:
        assert db.get(Person, si.pid) is None
        assert not db.query(HealthRecord).filter(HealthRecord.person_id == si.pid).count()
        assert not db.query(StoredFile).filter(StoredFile.household_id == si.pid).count()
    # Prasanna is Amma's only guardian but no other adult remains: deleting takes Amma's records too
    pr2, si2, amma2 = family()
    assert pr2.post(f"/api/v2/people/{amma2}/guardians", json={"user_id": si2.uid}).status_code == 200
    assert pr2.post("/api/v1/auth/account/delete", json={"confirm": "DELETE"}).status_code == 200
    assert si2.get(f"/api/v2/people/{amma2}").json()["access"] == "guardian"     # Amma stays with Sita
    pr3, si3, amma3 = family()
    assert pr3.post("/api/v1/auth/account/delete", json={"confirm": "DELETE"}).status_code == 409   # Sita could take over: hand over first


def test_purge_removes_dependents_after_30_days():
    from api import people
    from api.db import session
    from api.models import Person
    pr, si, amma = family()
    assert pr.delete(f"/api/v2/people/{amma}").status_code == 200
    with session() as db:
        db.get(Person, amma).removed -= 31 * 86400
        db.flush()
        people.purge(db)
    with session() as db:
        assert db.get(Person, amma) is None


def test_google_signin_creates_then_signs_in(monkeypatch):
    from api import auth
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "x.apps.googleusercontent.com")
    em = f"g{uuid.uuid4().hex[:8]}@gmail.com"
    monkeypatch.setattr(auth, "google_claims", lambda c: {"email": em, "name": "Gita", "email_verified": "true"} if c == "good" else {})
    c = TestClient(server.app)
    c.__enter__()
    c.headers.update(H)
    assert c.get("/api/v1/auth/config").json()["google"] == "x.apps.googleusercontent.com"
    assert c.post("/api/v1/auth/google", json={"credential": "bad", "terms": True}).status_code == 400
    assert c.post("/api/v1/auth/google", json={"credential": "good"}).status_code == 400          # new account needs the terms
    r = c.post("/api/v1/auth/google", json={"credential": "good", "terms": True})
    assert r.status_code == 200 and r.json()["new"] is True
    assert c.get("/api/v2/me").json()["user"]["email"] == em
    c2 = TestClient(server.app)
    c2.__enter__()
    c2.headers.update(H)
    r = c2.post("/api/v1/auth/google", json={"credential": "good"})                                 # existing: no terms needed
    assert r.status_code == 200 and r.json()["new"] is False
    monkeypatch.delenv("GOOGLE_CLIENT_ID")
    assert c2.post("/api/v1/auth/google", json={"credential": "good"}).status_code == 503


def test_ask_to_share_notifies_owner_once_a_day():
    pr, si, amma = family()
    # Prasanna sees only Sita's Medical ID, so he may ask; the note goes to Sita alone
    r = pr.post(f"/api/v2/people/{si.pid}/ask-share", json={"level": "summary"})
    assert r.status_code == 200 and r.json().get("asked") == 1, r.text
    assert pr.post(f"/api/v2/people/{si.pid}/ask-share", json={"level": "all"}).json().get("already") is True
    notes = si.get("/api/v2/inbox").json()
    assert any("asks you to share" in n["title"] for n in notes["items"]), notes
    # nothing changed: the ask is not a grant
    lv = {x["userId"]: x["level"] for x in si.get(f"/api/v2/people/{si.pid}/sharing").json()}
    assert lv[pr.uid] == "medid"
    # someone who already sees everything (the guardian of a dependent) has nothing to ask for
    assert pr.post(f"/api/v2/people/{amma}/ask-share", json={"level": "all"}).status_code == 400
    assert pr.post(f"/api/v2/people/{si.pid}/ask-share", json={"level": "owner"}).status_code == 400


def test_a_new_child_gets_both_parents_and_a_call_name():
    pr, si, amma = family()
    kid = pr.post("/api/v2/people", json={"name": "Baby Asha", "dependent": True, "profile": {"sex": "female", "dob": "2026-09-01"}}).json()
    # Sita (joined as Wife) is a guardian of the baby from the start; an elder dependent stays with whoever added her
    assert si.get(f"/api/v2/people/{kid['id']}").json()["access"] == "guardian"
    assert si.get(f"/api/v2/people/{amma}").json()["access"] != "guardian"
    r = pr.put(f"/api/v2/people/{pr.pid}", json={"name": "DADDALA PRASANNA", "profile": {**PROFILE, "callName": "Prasanna"}})
    assert r.status_code == 200, r.text
    assert pr.get(f"/api/v2/people/{pr.pid}").json()["profile"]["callName"] == "Prasanna"


def test_snooze_visit_note_and_quiet_hours():
    pr, si, amma = family()
    assert pr.post(f"/api/v2/people/{amma}/snooze", json={"time": "08:00", "minutes": 10}).json()["ok"] is True
    assert si.post(f"/api/v2/people/{amma}/snooze", json={"time": "08:00"}).status_code == 403   # not her guardian
    assert pr.post(f"/api/v2/people/{pr.pid}/records", json={"kind": "visitnote", "day": "2026-11-10", "data": {}}).status_code == 400
    r = pr.post(f"/api/v2/people/{pr.pid}/records", json={"kind": "visitnote", "day": "2026-11-10", "data": {"note": "BP better", "follow": "2026-12-10"}})
    assert r.status_code == 200, r.text
    assert pr.put("/api/v2/notify-prefs/quiet", json={"quiet": "22:00-07:00", "morning": True}).status_code == 200
    assert pr.get("/api/v2/notify-prefs/quiet").json() == {"quiet": "22:00-07:00", "morning": True}
    assert pr.put("/api/v2/notify-prefs/quiet", json={"quiet": "late"}).status_code == 422


def test_authenticator_app_sign_in():
    from api import totp
    pr = person("Totp")
    s = pr.post("/api/v1/auth/totp/setup").json()
    assert pr.post("/api/v1/auth/totp/enable", json={"flow": s["flow"], "code": "000000"}).status_code == 400
    import time as _t
    code = totp._code(s["secret"], int(_t.time() // 30))
    assert pr.post("/api/v1/auth/totp/enable", json={"flow": s["flow"], "code": code}).json()["user"]["authApp"] is True
    c = TestClient(server.app)
    c.__enter__()
    c.headers.update(H)
    r = c.post("/api/v1/auth/password/login", json={"id": pr.email, "password": "Zq!8vB#2mLp@9xT"}).json()
    assert r.get("channel") == "app" and r.get("step"), r
    assert c.post("/api/v1/auth/step/verify", json={"flow": r["step"], "code": code}).status_code == 400   # a code works once
    nxt = totp._code(s["secret"], int(_t.time() // 30) + 1)
    assert c.post("/api/v1/auth/step/verify", json={"flow": r["step"], "code": nxt}).status_code == 200


def test_photos_of_one_report_are_kept_as_one_pdf():
    import io
    from PIL import Image
    from api.people import _pages_pdf
    def jpg(c):
        b = io.BytesIO(); Image.new("RGB", (600, 800), c).save(b, "JPEG"); return b.getvalue()
    pdf = _pages_pdf([jpg("white"), jpg("gray"), jpg("white")])
    assert pdf[:4] == b"%PDF"
    from pypdf import PdfReader
    assert len(PdfReader(io.BytesIO(pdf)).pages) == 3
