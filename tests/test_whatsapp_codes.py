"""Sign-in codes by WhatsApp (12 Dec 2026): an approved authentication template in WA_TEMPLATE_OTP turns mobile codes back on,
goes before SMS, falls back to SMS when a send fails, and never keeps the code in the outbox log."""
import os
import random

os.environ.setdefault("PWNED_CHECK", "0")
os.environ.setdefault("OTP_DEMO", "1")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_whatsapp_codes.db"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
from api import messaging, whatsapp  # noqa: E402

H = {"x-tht": "1"}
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
