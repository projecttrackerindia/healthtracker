"""WhatsApp for the clinic queue, visits, refills, family alerts and blood requests (12 Dec 2026).

Only people who opted in get these, only through approved templates, and the text names a token number or a time,
never a doctor, a clinic, a medicine or a test. Walk-ins without the app get token updates only when the counter
ticked that they asked for them."""
import os
import uuid

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_whatsapp_queue.db"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from api.fieldcrypt import email_key, phone_key  # noqa: E402
import server  # noqa: E402
from api import whatsapp  # noqa: E402
from api.db import Base, engine, session  # noqa: E402
from api.models import Household, NoticePref, PartnerUser, Store, Token, User  # noqa: E402
from api.security import hash_pw  # noqa: E402

H = {"x-tht": "1"}
PW = "Zq!8vB#2mLp@9xT"
Base.metadata.create_all(engine)
ENVS = {"WA_TEMPLATE_QUEUE": "uh_queue_update", "WA_TEMPLATE_VISIT": "uh_visit_update", "WA_TEMPLATE_REFILL": "uh_refill",
        "WA_TEMPLATE_FAMILY": "uh_family_alert", "WA_TEMPLATE_BLOOD": "uh_blood_request", "WA_TEMPLATE_REPORT": "uh_report_ready",
        "WA_TEMPLATE_ORDER": "uh_order_update"}


@pytest.fixture
def wa(monkeypatch):
    monkeypatch.setenv("WA_TOKEN", "t")
    monkeypatch.setenv("WA_PHONE_ID", "123")
    for k, v in ENVS.items():
        monkeypatch.setenv(k, v)
    posts = []
    monkeypatch.setattr(whatsapp, "_post", lambda p: posts.append(p) or {"messages": [{"id": "x"}]})
    return posts


def sent(posts, name):
    return [[x["text"] for x in p["template"]["components"][0]["parameters"]] for p in posts
            if p.get("type") == "template" and p["template"]["name"] == name]


def a_clinic():
    tag = uuid.uuid4().hex[:8]
    with session() as db:
        s = Store(kind="hospital", name=f"Sunrise {tag}", city="Chennai", lat=13.0, lng=80.2, active=True)
        db.add(s)
        db.flush()
        owner = PartnerUser(store_id=s.id, email=f"o{tag}@cl.test", name="Reception", role="owner", pw_hash=hash_pw(PW), active=True, must_change=False)
        doc = PartnerUser(store_id=s.id, email=f"d{tag}@cl.test", name="Dr Rao", role="doctor", reg_no="TNMC/1", specialty="Oncology",
                          verified=True, pw_hash=hash_pw(PW), active=True, must_change=False)
        db.add_all([owner, doc])
        db.flush()
        return s.id, owner.email, doc.id


def counter(email):
    c = TestClient(server.app)
    c.__enter__()
    assert c.post("/api/partner/login", headers=H, json={"email": email, "password": PW}).status_code == 200
    return c


def app_user(opt_in=True):
    """A family account with a verified mobile, joined to the queue through the app."""
    c = TestClient(server.app)
    c.__enter__()
    key = uuid.uuid4().hex
    c.headers["X-DoKKo-Key"] = key
    c.post("/api/v1/hello", headers=H, json={"name": "Meera", "members": 2})
    phone = "+9198" + str(uuid.uuid4().int)[:8]
    with session() as db:
        from sqlalchemy import select
        hid = db.scalar(select(Household.id).where(Household.key == key))
        u = User(household_id=hid, phone=phone, phone_verified=True, email=None, name="Meera")
        db.add(u)
        db.flush()
        if opt_in:
            db.merge(NoticePref(user_id=u.id, prefs={"wa": True}))
    return c, phone


def walk_in(c, sid, did, name, phone="", wa_ok=False):
    return c.post("/api/partner/queue/add", headers=H, json={"store": sid, "doctor": did, "member": name, "phone": phone, "why": "Chemo review", "wa": wa_ok}).json()


def test_walk_in_who_asked_gets_queue_updates_with_number_only(wa):
    sid, owner, did = a_clinic()
    c = counter(owner)
    walk_in(c, sid, did, "First")
    t = walk_in(c, sid, did, "Lakshmi", "9444012345", True)
    walk_in(c, sid, did, "No phone", "", True)              # ticked without a number: nothing can be sent
    msgs = sent(wa, "uh_queue_update")
    assert msgs == [[str(t["number"]), "you are in the queue with 1 person ahead. We will message you when your turn is close"]]
    assert wa[-1]["to"] == "919444012345"
    c.post(f"/api/partner/queue/next?doctor={did}")         # First goes in; only they are ahead of Lakshmi now
    c.post(f"/api/partner/queue/next?doctor={did}")         # Lakshmi is called
    msgs = sent(wa, "uh_queue_update")
    texts = " ".join(m[1] for m in msgs)
    assert "1 person is ahead of you" in texts and "it is your turn now" in texts
    assert all("Rao" not in m[1] and "Sunrise" not in m[1] and "Chemo" not in m[1] and "Oncology" not in m[1] for m in msgs)
    assert sum("ahead of you" in m[1] for m in msgs) == 1   # told once, not at every move


def test_walk_in_who_did_not_ask_gets_nothing(wa):
    sid, owner, did = a_clinic()
    c = counter(owner)
    walk_in(c, sid, did, "Ravi", "9444012346", False)
    c.post(f"/api/partner/queue/next?doctor={did}")
    c.post("/api/partner/queue/late", headers=H, json={"doctor": did, "minutes": 20})
    assert not sent(wa, "uh_queue_update")


def test_doctor_late_reaches_waiting_walk_ins_who_asked(wa):
    sid, owner, did = a_clinic()
    c = counter(owner)
    walk_in(c, sid, did, "A", "9444012347", True)
    wa.clear()
    r = c.post("/api/partner/queue/late", headers=H, json={"doctor": did, "minutes": 20}).json()
    assert r["told"] == 1 and "running about 20 minutes late" in sent(wa, "uh_queue_update")[0][1]


def test_app_family_opted_in_gets_called_on_whatsapp_and_one_who_did_not_does_not(wa):
    sid, owner, did = a_clinic()
    a, pa = app_user(True)
    b, pb = app_user(False)
    ta = a.post("/api/v1/queue", json={"store": sid, "doctor": did, "member": "Meera"}).json()
    b.post("/api/v1/queue", json={"store": sid, "doctor": did, "member": "Arjun"})
    c = counter(owner)
    c.post(f"/api/partner/queue/next?doctor={did}")
    to = [p["to"] for p in wa if p["template"]["name"] == "uh_queue_update"]
    assert pa.lstrip("+") in to and pb.lstrip("+") not in to
    assert [str(ta["number"]), "it is your turn now. Please go to the consulting room"] in sent(wa, "uh_queue_update")


def test_unmapped_kinds_need_words_written_for_whatsapp(wa):
    """An appointment notice's title can name a clinic or doctor, so without its own WhatsApp line it is not sent."""
    from api.inbox import notify
    _, phone = app_user(True)
    with session() as db:
        from sqlalchemy import select
        hid = db.scalar(select(User.household_id).where(User.phone_ix == phone_key(phone)))
        notify(db, hid, "appointment", "Oncology at Sunrise: visit confirmed", "x")
        notify(db, hid, "appointment", "x", "x", wa=("WA_TEMPLATE_VISIT", ["it is confirmed for Mon 15 Dec, 10:30 AM"]))
        notify(db, hid, "lab_result", "Your report is ready · Sunrise", "HbA1c")     # was never sent before: lab_result had no category
        notify(db, hid, "meds", "x", "x", wa=("WA_TEMPLATE_REFILL", ["{whose}", "in 3 days"]))
        notify(db, hid, "order", "x", "x", wa=())                                     # explicitly not on WhatsApp
    assert sent(wa, "uh_visit_update") == [["it is confirmed for Mon 15 Dec, 10:30 AM"]]
    assert sent(wa, "uh_report_ready") == [["your"]]
    assert sent(wa, "uh_refill") == [["your", "in 3 days"]]
    assert not sent(wa, "uh_order_update")
    assert "Oncology" not in str(wa)


def test_nothing_without_the_template_setting(wa, monkeypatch):
    monkeypatch.delenv("WA_TEMPLATE_QUEUE")
    sid, owner, did = a_clinic()
    c = counter(owner)
    walk_in(c, sid, did, "Lakshmi", "9444012348", True)
    c.post(f"/api/partner/queue/next?doctor={did}")
    assert not wa
