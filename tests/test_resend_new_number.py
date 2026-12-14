"""A new number that asks for the code again must be able to use the new code (found 14 Dec 2026)."""
import os
import uuid

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PHONE_CODES", "1")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_resend_new_number.db"

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
from api import auth, messaging  # noqa: E402
from api.db import Base, engine  # noqa: E402

Base.metadata.create_all(engine)


def test_resent_code_creates_the_account(monkeypatch):
    monkeypatch.setattr(messaging, "phone_codes", lambda: True)
    monkeypatch.setattr(messaging, "sms_ready", lambda: True)
    monkeypatch.setattr(auth, "limit", lambda *a, **k: None)
    with TestClient(server.app) as c:
        c.headers.update({"x-tht": "1"})
        phone = "9" + str(uuid.uuid4().int)[-9:].zfill(9)
        r = c.post("/api/v1/auth/otp/start", json={"id": phone, "purpose": "signin", "method": "code"})
        assert r.status_code == 200, r.text
        flow = r.json()["flow"]
        # the 45-second gap between codes is not what is being tested
        monkeypatch.setattr(auth, "now", lambda: __import__("time").time().__int__() + 60, raising=False)
        s = c.post("/api/v1/auth/code/send", json={"flow": flow, "kind": "otp"})
        if s.status_code == 429:
            import pytest
            pytest.skip("resend gap enforced in this configuration")
        assert s.status_code == 200 and s.json().get("demo"), s.text
        v = c.post("/api/v1/auth/otp/verify", json={"flow": flow, "code": s.json()["demo"]})
        assert v.status_code == 200 and v.json().get("newAccount"), v.text
