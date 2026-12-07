"""Lock-screen privacy: phone notifications carry no health detail unless the person turns details on."""
import os
import uuid

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_lock.db"

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
from api import inbox  # noqa: E402
from api.db import Base, engine  # noqa: E402

Base.metadata.create_all(engine)
H = {"x-tht": "1"}


def test_default_hides_medicine_names():
    lock = dict(inbox.LOCK_DEFAULT)
    out = inbox.for_lock({"title": "Evening medicines", "body": "Levothyroxine 50 mcg", "act": {"x": 1}}, "meds", lock)
    assert out["title"] == "A reminder is due now" and "Levothyroxine" not in out["body"] and out["act"] == {"x": 1}


def test_results_never_shown_even_with_details_on():
    out = inbox.for_lock({"title": "TSH is high", "body": "6.8"}, "results", {"details": True, "token": True, "delivery": True})
    assert "TSH" not in out["title"] + out["body"]


def test_token_and_delivery_keep_the_title_only():
    lock = dict(inbox.LOCK_DEFAULT)
    t = inbox.for_lock({"title": "Token 14 · 5 ahead", "body": "Dr Rao, Thyroid clinic"}, "token", lock)
    assert t["title"] == "Token 14 · 5 ahead" and t["body"] == ""
    d = inbox.for_lock({"title": "On the way · 12 minutes", "body": "Atorvastatin, Vitamin D3"}, "delivery", lock)
    assert d["body"] == ""
    lock["token"] = False
    assert inbox.for_lock({"title": "Token 14", "body": ""}, "token", lock)["title"] == "You have an update"


def test_sos_always_in_full_and_details_on_passes_through():
    m = {"title": "SOS from Raman", "body": "Location attached"}
    assert inbox.for_lock(m, "open", {"details": False}) == m
    m2 = {"title": "Evening medicines", "body": "Levothyroxine"}
    assert inbox.for_lock(m2, "meds", {"details": True, "token": True, "delivery": True}) == m2


def test_language_and_categories():
    assert inbox.for_lock({"title": "x", "body": "y"}, "meds", {"details": False}, "te")["title"] == "ఇప్పుడు ఒక రిమైండర్ ఉంది"
    assert inbox.lock_cat("sos") == "open" and inbox.lock_cat("lab_result") == "results" and inbox.lock_cat("order") == "delivery"
    assert inbox.lock_cat("visits", "Token 9 is next") == "token" and inbox.lock_cat("payment") == "other"


def test_lock_prefs_api():
    c = TestClient(server.app)
    c.__enter__()
    c.headers.update(H)
    u = uuid.uuid4().hex[:8]
    r = c.post("/api/v1/auth/signup/start", json={"name": "Lakshmi R", "email": f"{u}@example.com", "phone": "9" + str(uuid.uuid4().int)[-9:].zfill(9), "password": "Zq!8vB#2mLp@9xT", "terms": True})
    assert c.post("/api/v1/auth/signup/verify", json={"flow": r.json()["flow"], "code": r.json()["demo"]}).status_code == 200
    assert c.get("/api/v2/notify-prefs/lock").json() == {"details": False, "token": True, "delivery": True, "chosen": False}
    assert c.put("/api/v2/notify-prefs/lock", json={"details": True}).json()["details"] is True
    got = c.get("/api/v2/notify-prefs/lock").json()
    assert got["details"] is True and got["chosen"] is True     # asked once, when reminders are first set up
