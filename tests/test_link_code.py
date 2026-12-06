"""Family code: 6 digits, one use, 60 seconds; the person joining chooses what the family may see."""
import os
import time
import uuid

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_linkcode.db"

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
from api.db import Base, engine, session  # noqa: E402
from api.models import Grant, LinkCode  # noqa: E402

Base.metadata.create_all(engine)
H = {"x-tht": "1"}


def person(name):
    c = TestClient(server.app)
    c.__enter__()
    c.headers.update(H)
    u = uuid.uuid4().hex[:8]
    r = c.post("/api/v1/auth/signup/start", json={"name": name, "email": f"{u}@example.com", "phone": "9" + str(uuid.uuid4().int)[-9:].zfill(9), "password": "Zq!8vB#2mLp@9xT", "terms": True})
    assert c.post("/api/v1/auth/signup/verify", json={"flow": r.json()["flow"], "code": r.json()["demo"]}).status_code == 200
    c.pid = c.post("/api/v2/people", json={"name": name, "profile": {"sex": "female", "dob": "1990-01-01"}}).json()["id"]
    return c


def test_code_links_once_and_grants_only_the_choice():
    a, b = person("Lakshmi R"), person("Karthik S")
    code = a.post("/api/v2/household/link-code", json={}).json()["code"]
    assert len(code) == 6 and code.isdigit()
    assert a.post("/api/v2/household/link-code/join", json={"code": code}).status_code == 400      # own code
    r = b.post("/api/v2/household/link-code/join", json={"code": code[:3] + " " + code[3:], "share": "summary"})
    assert r.status_code == 200, r.text
    assert r.json()["by"] == "Lakshmi R"
    with session() as db:
        g = db.query(Grant).filter(Grant.person_id == b.pid).all()
        assert len(g) == 1 and g[0].level == "summary"
    c = person("Someone Else")
    assert c.post("/api/v2/household/link-code/join", json={"code": code}).status_code == 400    # used


def test_new_code_ends_the_old_and_codes_expire():
    a, b = person("Lakshmi R"), person("Raman K")
    c1 = a.post("/api/v2/household/link-code", json={}).json()["code"]
    c2 = a.post("/api/v2/household/link-code", json={}).json()["code"]
    if c1 != c2:
        assert b.post("/api/v2/household/link-code/join", json={"code": c1}).status_code == 400
    with session() as db:
        for x in db.query(LinkCode).all():
            x.expires = int(time.time()) - 1
        db.commit()
    assert b.post("/api/v2/household/link-code/join", json={"code": c2}).status_code == 400


def test_nothing_shared_by_default():
    a, b = person("Lakshmi R"), person("Arjun P")
    code = a.post("/api/v2/household/link-code", json={}).json()["code"]
    assert b.post("/api/v2/household/link-code/join", json={"code": code}).status_code == 200
    with session() as db:
        assert db.query(Grant).filter(Grant.person_id == b.pid).count() == 0
    assert b.post("/api/v2/household/link-code/join", json={"code": "12345"}).status_code in (400, 422)
