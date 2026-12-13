"""Sign-in codes by WhatsApp (12 Dec 2026): an approved authentication template in WA_TEMPLATE_OTP turns mobile codes back on,
goes before SMS, falls back to SMS when a send fails, and never keeps the code in the outbox log."""
import os
import random

os.environ.setdefault("PWNED_CHECK", "0")
os.environ.setdefault("OTP_DEMO", "1")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_whatsapp_codes.db"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from api.fieldcrypt import email_key, phone_key  # noqa: E402
import server  # noqa: E402
from api import messaging, whatsapp  # noqa: E402

H = {"x-tht": "1"}
REAL_POST = whatsapp._post
SMS_KEYS = ("MSG91_AUTH_KEY", "MSG91_TEMPLATE_ID", "TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "FIREBASE_WEB_API_KEY", "PHONE_CODES")


@pytest.fixture
def wa(monkeypatch):
    for k in SMS_KEYS:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("WA_TOKEN", "t")
    monkeypatch.setenv("WA_PHONE_ID", "123")
    monkeypatch.setenv("WA_TEMPLATE_OTP", "uh_code")
    posts = []
    monkeypatch.setattr(whatsapp, "_post", lambda p: posts.append(p) or {"messages": [{"id": "x"}]})
    return posts


def test_template_turns_mobile_codes_on_even_outside_demo(wa, monkeypatch):
    monkeypatch.setenv("OTP_DEMO", "0")
    assert messaging.phone_codes() and messaging.sms_mode() == "whatsapp" and messaging.sms_ready()
    monkeypatch.setenv("PHONE_CODES", "0")   # the explicit off switch still wins
    assert not messaging.phone_codes() and messaging.sms_mode() == ""


def test_no_template_means_no_whatsapp_codes(wa, monkeypatch):
    monkeypatch.delenv("WA_TEMPLATE_OTP")
    monkeypatch.setenv("OTP_DEMO", "0")
    assert not whatsapp.otp_ready() and not messaging.phone_codes()


def test_payload_has_code_in_body_and_copy_button_and_log_hides_it(wa):
    assert messaging.send_sms("+919876543210", "482913") == "whatsapp"
    p = wa[-1]
    assert p["to"] == "919876543210" and p["type"] == "template" and p["template"]["name"] == "uh_code"
    body, button = p["template"]["components"]
    assert body["parameters"][0]["text"] == "482913"
    assert button["sub_type"] == "url" and button["index"] == "0" and button["parameters"][0]["text"] == "482913"
    assert not any("482913" in str(x) for x in whatsapp.SENT)


def test_falls_back_to_sms_when_whatsapp_fails(wa, monkeypatch):
    monkeypatch.setenv("MSG91_AUTH_KEY", "k")
    monkeypatch.setenv("MSG91_TEMPLATE_ID", "tpl")
    monkeypatch.setattr(whatsapp, "_post", lambda p: (_ for _ in ()).throw(RuntimeError("WhatsApp 400: not a WhatsApp user")))
    urls = []

    class R:
        def read(self):
            return b"{}"
    monkeypatch.setattr(messaging.urllib.request, "urlopen", lambda req, timeout=0: urls.append(req.full_url) or R())
    assert messaging.send_sms("+919876543210", "111222") == "sms"
    assert urls and "msg91.com" in urls[0]


def test_failure_without_sms_is_reported(wa, monkeypatch):
    monkeypatch.setattr(whatsapp, "_post", lambda p: (_ for _ in ()).throw(RuntimeError("WhatsApp 401")))
    with pytest.raises(RuntimeError):
        messaging.send_sms("+919876543210", "111222")


def test_signin_flow_says_whatsapp(wa):
    c = TestClient(server.app)
    c.__enter__()
    ph = "9" + "".join(random.choice("0123456789") for _ in range(9))
    s = c.post("/api/v1/auth/otp/start", json={"id": ph}, headers=H).json()
    assert s["channel"] == "phone" and s.get("wa") is True and s.get("demo"), s
    assert wa and wa[-1]["template"]["components"][0]["parameters"][0]["text"] == s["demo"]


def test_notice_template_value_has_no_line_breaks(wa, monkeypatch):
    monkeypatch.setenv("WA_TEMPLATE_NOTICE", "uh_notice")
    assert whatsapp.send("+919876543210", "Lab report ready\nApollo Diagnostics\n\nurbanhealth.in/app")
    v = wa[-1]["template"]["components"][0]["parameters"][0]["text"]
    assert "\n" not in v and v == "Lab report ready · Apollo Diagnostics · urbanhealth.in/app"


# ---- Dec 2026: retries, email backup, opt-in updates ----------------------------------------------------------------------------------
def test_one_retry_on_a_passing_failure(wa, monkeypatch):
    calls = []

    def flaky(p):
        calls.append(1)
        if len(calls) == 1:
            raise whatsapp.Retry(503, "busy")
        return {"messages": [{"id": "x"}]}
    monkeypatch.setattr(whatsapp, "_post", REAL_POST)
    monkeypatch.setattr(whatsapp, "_post_once", flaky)
    monkeypatch.setattr(whatsapp, "RETRY_WAIT", 0)
    whatsapp.send_otp("+919876543210", "123456")
    assert len(calls) == 2


def test_no_retry_on_a_real_refusal(wa, monkeypatch):
    calls = []

    def refuse(p):
        calls.append(1)
        raise RuntimeError("WhatsApp 400: bad template")
    monkeypatch.setattr(whatsapp, "_post", REAL_POST)
    monkeypatch.setattr(whatsapp, "_post_once", refuse)
    with pytest.raises(RuntimeError):
        whatsapp.send_otp("+919876543210", "123456")
    assert len(calls) == 1


def _account(c, ph, email):
    s = c.post("/api/v1/auth/otp/start", json={"id": ph}, headers=H).json()
    v = c.post("/api/v1/auth/otp/verify", json={"flow": s["flow"], "code": s["demo"], "wa": True}, headers=H).json()
    r = c.post("/api/v1/auth/otp/create", json={"flow": v["newAccount"], "name": "Ravi Kumar", "terms": True}, headers=H)
    assert r.status_code == 200, r.text
    from api.db import session
    from api.models import Household, OtpCode, User
    import uuid
    with session() as db:
        u = db.query(User).filter(User.phone_ix == phone_key("+91" + ph)).one()
        if not u.household_id:   # the app's first load makes the household
            h = Household(key=uuid.uuid4().hex)
            db.add(h)
            db.flush()
            u.household_id = h.id
        u.email = email or None
        db.query(OtpCode).update({"created": OtpCode.created - 120})
        db.commit()
        return u.id


def _client():
    c = TestClient(server.app)
    c.__enter__()
    return c


def test_whatsapp_failure_falls_back_to_the_account_email(wa, monkeypatch):
    c = _client()
    ph = "9" + "".join(random.choice("0123456789") for _ in range(9))
    _account(c, ph, f"r{ph}@example.com")
    c2 = _client()
    monkeypatch.setattr(whatsapp, "_post", lambda p: (_ for _ in ()).throw(RuntimeError("WhatsApp 400: not on WhatsApp")))
    mails = []
    monkeypatch.setattr(messaging, "email_ready", lambda: True)
    monkeypatch.setattr(messaging, "send_email", lambda to, code, purpose: mails.append((to, code)))
    s = c2.post("/api/v1/auth/otp/start", json={"id": ph}, headers=H).json()
    assert s.get("viaEmail") and "@" in s["sentTo"] and mails and mails[0][0] == f"r{ph}@example.com"
    v = c2.post("/api/v1/auth/otp/verify", json={"flow": s["flow"], "code": mails[0][1]}, headers=H)
    assert v.status_code == 200, v.text   # the emailed code proves the mobile sign-in


def test_send_it_to_my_email_instead(wa, monkeypatch):
    c = _client()
    ph = "9" + "".join(random.choice("0123456789") for _ in range(9))
    _account(c, ph, f"e{ph}@example.com")
    c2 = _client()
    s = c2.post("/api/v1/auth/otp/start", json={"id": ph}, headers=H).json()
    assert s.get("wa")
    from api.db import session
    from api.models import OtpCode
    with session() as db:
        db.query(OtpCode).update({"created": OtpCode.created - 120})
        db.commit()
    mails = []
    monkeypatch.setattr(messaging, "email_ready", lambda: True)
    monkeypatch.setattr(messaging, "send_email", lambda to, code, purpose: mails.append((to, code)))
    r = c2.post("/api/v1/auth/code/send", json={"flow": s["flow"], "kind": "otp", "to": "email"}, headers=H).json()
    assert r.get("viaEmail") and mails[0][0] == f"e{ph}@example.com"
    assert c2.post("/api/v1/auth/otp/verify", json={"flow": s["flow"], "code": mails[0][1]}, headers=H).status_code == 200


def test_whatsapp_updates_are_opt_in(wa):
    c = _client()
    c.headers.update(H)
    ph = "9" + "".join(random.choice("0123456789") for _ in range(9))
    s = c.post("/api/v1/auth/otp/start", json={"id": ph}).json()
    v = c.post("/api/v1/auth/otp/verify", json={"flow": s["flow"], "code": s["demo"]}).json()   # not ticked
    assert c.post("/api/v1/auth/otp/create", json={"flow": v["newAccount"], "name": "Meena S", "terms": True}).status_code == 200
    prefs = {p["key"]: p["on"] for p in c.get("/api/v2/notify-prefs").json()}
    assert prefs["wa"] is False and prefs["offers"] is False and prefs["meds"] is True
    assert c.put("/api/v2/notify-prefs", json={"key": "wa", "on": True}).status_code == 200
    assert {p["key"]: p["on"] for p in c.get("/api/v2/notify-prefs").json()}["wa"] is True


def test_ticking_whatsapp_at_sign_up_turns_it_on(wa):
    c = _client()
    c.headers.update(H)
    ph = "9" + "".join(random.choice("0123456789") for _ in range(9))
    _account(c, ph, "")
    assert {p["key"]: p["on"] for p in c.get("/api/v2/notify-prefs").json()}["wa"] is True


def test_report_update_goes_only_to_opted_in_people_without_details(wa, monkeypatch):
    from api import inbox
    from api.db import session
    from api.models import NoticePref, User
    monkeypatch.setenv("WA_TEMPLATE_REPORT", "uh_report_ready")
    monkeypatch.setenv("WA_TEMPLATE_ORDER", "uh_order_update")
    c = _client()
    ph = "9" + "".join(random.choice("0123456789") for _ in range(9))
    uid = _account(c, ph, "")
    with session() as db:
        hid = db.get(User, uid).household_id
        wa.clear()
        assert inbox.wa_notify(db, hid, "report", "HbA1c report from Apollo is ready") == 1
        assert wa[-1]["template"]["name"] == "uh_report_ready" and wa[-1]["template"]["components"][0]["parameters"][0]["text"] == "your"
        assert "HbA1c" not in str(wa)
        assert inbox.wa_notify(db, hid, "lab", "HbA1c is due around 3 Jan") == 1
        assert "HbA1c" not in str(wa[-1]) and "recheck" in str(wa[-1])
        assert inbox.wa_notify(db, hid, "family", "Asha joined") == 0      # no template for this kind
        pr = db.get(NoticePref, uid)
        pr.prefs = {**pr.prefs, "wa": False}
        db.commit()
        assert inbox.wa_notify(db, hid, "report", "x") == 0                # turned off: nothing on WhatsApp


def test_medicine_reminder_by_whatsapp_carries_time_not_names(wa, monkeypatch):
    from datetime import datetime
    from api import reminders
    from api.db import session
    from api.models import HealthRecord, Person, User
    from api.family import encrypt
    monkeypatch.setenv("WA_TEMPLATE_MED", "uh_med_reminder")
    c = _client()
    ph = "9" + "".join(random.choice("0123456789") for _ in range(9))
    uid = _account(c, ph, "")
    with session() as db:
        u = db.get(User, uid)
        p = Person(household_id=u.household_id, name="Ravi Kumar", owner_user=uid, blob=encrypt({}))
        db.add(p)
        db.flush()
        db.add(HealthRecord(person_id=p.id, kind="med", blob=encrypt({"name": "Metformin 500", "times": ["08:00"]}), day="2026-12-12", by_user=uid))
        db.commit()
        wa.clear()
        reminders.tick_people(db, datetime(2026, 12, 12, 8, 5, tzinfo=reminders.IST))
        db.commit()
    sent = [x for x in wa if x.get("template", {}).get("name") == "uh_med_reminder"]
    assert sent and [q["text"] for q in sent[0]["template"]["components"][0]["parameters"]] == ["your", "8:00 AM"]
    assert "Metformin" not in str(sent)
