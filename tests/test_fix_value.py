"""A value is wrong: the person corrects one value; the first reading stays beside it.

Run: python -m pytest -q tests/test_fix_value.py
"""
import os
import uuid

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_fixvalue.db"

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
from api.db import Base, engine  # noqa: E402

H = {"x-tht": "1"}
PW = "Zq!8vB#2mLp@9xT"
Base.metadata.create_all(engine)


def family():
    c = TestClient(server.app)
    c.__enter__()
    c.headers.update(H)
    u = uuid.uuid4().hex[:8]
    r = c.post("/api/v1/auth/signup/start", json={"name": "Lakshmi R", "email": f"{u}@example.com", "phone": "9" + str(uuid.uuid4().int)[-9:].zfill(9), "password": PW, "terms": True})
    r = c.post("/api/v1/auth/signup/verify", json={"flow": r.json()["flow"], "code": r.json()["demo"]})
    assert r.status_code == 200, r.text
    c.pid = c.post("/api/v2/people", json={"name": "Lakshmi R", "profile": {"sex": "female", "dob": "1992-04-12"}}).json()["id"]
    fs = [{"code": "vitd", "test": "Vitamin D", "value": 18, "unit": "ng/mL", "ref": "30 - 100", "flag": "low"},
          {"code": "tsh", "test": "TSH", "value": 6.8, "unit": "uIU/mL", "ref": "0.4 - 4.0", "flag": "high"},
          {"code": "hb", "test": "Haemoglobin", "value": 12.8, "unit": "g/dL", "ref": "12.0 - 15.0", "flag": "normal"}]
    r = c.post(f"/api/v2/people/{c.pid}/records", json={"kind": "report", "data": {"title": "Blood test", "day": "2026-12-05", "findings": fs}})
    assert r.status_code == 200, r.text
    c.rid = r.json()["id"]
    return c


def test_number_fix_keeps_the_first_reading():
    c = family()
    r = c.post(f"/api/v2/records/{c.rid}/finding", json={"i": 0, "why": "number", "value": "28.0"})
    assert r.status_code == 200, r.text
    f = r.json()["findings"][0]
    assert f["value"] == 28.0 and f["was"]["value"] == 18 and f["fixed"]["why"] == "number"
    assert f["flag"] == "low"   # 28 is still below the printed 30 - 100
    # a second correction keeps the very first reading
    f = c.post(f"/api/v2/records/{c.rid}/finding", json={"i": 0, "why": "number", "value": "32"}).json()["findings"][0]
    assert f["was"]["value"] == 18 and f["flag"] == "normal"


def test_number_fix_needs_a_number():
    c = family()
    assert c.post(f"/api/v2/records/{c.rid}/finding", json={"i": 0, "why": "number"}).status_code == 400


def test_range_or_mark_fix():
    c = family()
    f = c.post(f"/api/v2/records/{c.rid}/finding", json={"i": 1, "why": "range", "ref": "0.5 - 8.0"}).json()["findings"][1]
    assert f["ref"] == "0.5 - 8.0" and f["flag"] == "normal" and f["was"]["ref"] == "0.4 - 4.0"
    f = c.post(f"/api/v2/records/{c.rid}/finding", json={"i": 2, "why": "range", "flag": "low"}).json()["findings"][2]
    assert f["flag"] == "low" and f["was"]["flag"] == "normal"
    assert c.post(f"/api/v2/records/{c.rid}/finding", json={"i": 2, "why": "range"}).status_code == 400


def test_not_my_value_is_set_aside_not_deleted():
    c = family()
    r = c.post(f"/api/v2/records/{c.rid}/finding", json={"i": 2, "why": "notmine"})
    fs = r.json()["findings"]
    assert len(fs) == 3 and fs[2]["notMine"] is True and fs[2]["was"]["value"] == 12.8


def test_unknown_reason_refused():
    c = family()
    assert c.post(f"/api/v2/records/{c.rid}/finding", json={"i": 0, "why": "other"}).status_code == 400
