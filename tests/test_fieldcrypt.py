"""Personal and health columns are stored encrypted, read back as plain text, and old plaintext is moved over.

Run: python -m pytest -q tests/test_fieldcrypt.py
"""
import os
import secrets
import uuid

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_fieldcrypt.db"

from sqlalchemy import text  # noqa: E402

from api import keyrotate as KR  # noqa: E402
from api.db import Base, engine, session  # noqa: E402
from api.fieldcrypt import PREFIX, decrypt_str, encrypt_str  # noqa: E402
from api.models import Household, Notice, Order, Store  # noqa: E402

Base.metadata.create_all(engine)
MINE: list[str] = []


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def tidy():
    """These tests use their own keys: remove what they wrote, so tests that run after them never meet it."""
    yield
    with session() as db:
        for h in MINE:
            db.query(Notice).filter_by(household_id=h).delete()
            db.query(Order).filter_by(household_id=h).delete()
    MINE.clear()


def _raw(sql, **kw):
    with engine.connect() as c:
        return c.execute(text(sql), kw).scalar()


def test_columns_are_ciphertext_in_the_database_and_plain_in_python(monkeypatch):
    monkeypatch.setenv("DATA_KEY", secrets.token_hex(32))
    hid = uuid.uuid4().hex[:12]
    MINE.append(hid)
    with session() as db:
        db.add(Household(id=hid, key=uuid.uuid4().hex, name="F", city="Chennai"))
        s = Store(kind="pharmacy", name="Shop", city="Chennai", lat=13.0, lng=80.2, active=True)
        db.add(s)
        db.flush()
        db.add(Notice(household_id=hid, kind="report", title="Your report is ready · HbA1c 8.1", body="Diabetes review"))
        o = Order(household_id=hid, store_id=s.id, kind="med", items=[{"name": "Metformin 500"}], address="12 Anna Salai",
                  member="Amma", status="placed", timeline=[])
        db.add(o)
        db.flush()
        oid = o.id
    title = _raw("SELECT title FROM notices WHERE household_id=:h", h=hid)
    items = _raw("SELECT items FROM orders WHERE id=:i", i=oid)
    addr = _raw("SELECT address FROM orders WHERE id=:i", i=oid)
    assert title.startswith(PREFIX) and "HbA1c" not in title
    assert "Metformin" not in str(items) and PREFIX in str(items)
    assert addr.startswith(PREFIX) and "Anna" not in addr
    with session() as db:
        n = db.query(Notice).filter_by(household_id=hid).one()
        o = db.get(Order, oid)
        assert n.title == "Your report is ready · HbA1c 8.1" and n.body == "Diabetes review"
        assert o.items == [{"name": "Metformin 500"}] and o.address == "12 Anna Salai" and o.member == "Amma"


def test_value_bound_to_its_column():
    tok = encrypt_str("Amma", "orders.member")
    assert decrypt_str(tok, "orders.member") == "Amma"
    try:
        decrypt_str(tok, "people.name")
        raise AssertionError("a value moved to another column must not decrypt")
    except AssertionError:
        raise
    except Exception:
        pass


def test_text_that_looks_like_the_marker_is_kept(monkeypatch):
    hid = uuid.uuid4().hex[:12]
    MINE.append(hid)
    with session() as db:
        db.add(Notice(household_id=hid, kind="msg", title="e1: hello there", body=""))
    with session() as db:
        assert db.query(Notice).filter_by(household_id=hid).one().title == "e1: hello there"


def test_old_plaintext_is_encrypted_in_the_background_and_follows_a_rotation(monkeypatch):
    k1, k2 = secrets.token_hex(32), secrets.token_hex(32)
    monkeypatch.setenv("DATA_KEY", k1)
    hid = uuid.uuid4().hex[:12]
    MINE.append(hid)
    with engine.begin() as c:   # a row written before this release: plain text
        c.execute(text("INSERT INTO notices (household_id, member_id, kind, title, body, ref, t, read, to_user) "
                       "VALUES (:h, '', 'report', 'Lipid profile ready', 'old plain body', '{}', 1, 0, '')"), {"h": hid})
    with session() as db:
        assert db.query(Notice).filter_by(household_id=hid).one().title == "Lipid profile ready"   # still readable
    KR.tick(limit=100000)
    assert _raw("SELECT title FROM notices WHERE household_id=:h", h=hid).startswith(PREFIX)
    monkeypatch.setenv("DATA_KEY", k2)
    monkeypatch.setenv("DATA_KEY_PREV", k1)
    with session() as db:
        assert db.query(Notice).filter_by(household_id=hid).one().title == "Lipid profile ready"   # through a rotation
    KR.tick(limit=100000)
    monkeypatch.delenv("DATA_KEY_PREV")
    with session() as db:
        assert db.query(Notice).filter_by(household_id=hid).one().title == "Lipid profile ready"   # old key forgotten
