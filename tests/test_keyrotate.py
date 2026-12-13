"""Key rotation never loses a record: everything stays readable through a rotation, is moved to the new key and the
post-quantum format, an unknown value is never touched and blocks the next rotation.

Run: python -m pytest -q tests/test_keyrotate.py
"""
import os
import secrets
import uuid

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_keyrotate.db"

import pytest  # noqa: E402

from api import keyrotate as KR  # noqa: E402
from api import medid, storage  # noqa: E402
from api.db import Base, engine, session  # noqa: E402
from api.family import decrypt, encrypt  # noqa: E402
from api.models import Household, HouseholdState, MedicalId, Person, StoredFile  # noqa: E402

Base.metadata.create_all(engine)
K1, K2 = secrets.token_hex(32), secrets.token_hex(32)
MINE: list[str] = []


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setenv("DATA_KEY", K1)
    monkeypatch.delenv("DATA_KEY_PREV", raising=False)
    monkeypatch.setenv("PQC_AT_REST", "0")
    monkeypatch.delenv("S3_BUCKET", raising=False)
    yield
    with session() as db:            # these tests use their own keys: leave nothing behind for later tests
        for h in MINE:
            for m in (HouseholdState, MedicalId, StoredFile, Person):
                db.query(m).filter_by(household_id=h).delete()
    MINE.clear()


def _write():
    hid = uuid.uuid4().hex[:12]
    MINE.append(hid)
    state = {"people": [{"name": "Amma", "hb": 11.2}]}
    with session() as db:
        db.add(Household(id=hid, key=uuid.uuid4().hex, name="Test family", city="Chennai"))
        db.flush()
        db.add(HouseholdState(household_id=hid, version=1, blob=encrypt(state), sect={}, size=10))
        db.add(StoredFile(household_id=hid, file_id="f1", size=3, mime="application/pdf", name="r.pdf", by_user="u",
                          blob=storage.seal(b"%PDF-report"), where="db"))
        p = Person(household_id=hid, name="Amma", blob=encrypt({"blood": "B+", "dob": "1958"}))
        db.add(p)
        db.flush()
        db.add(MedicalId(member_id=p.id, household_id=hid, token=uuid.uuid4().hex[:20], blob=medid._seal({"blood": "B+"})))
    return hid, state


def _blobs(hid):
    with session() as db:
        return [db.get(HouseholdState, hid).blob, db.get(StoredFile, (hid, "f1")).blob,
                db.query(MedicalId).filter_by(household_id=hid).one().blob, db.query(Person).filter_by(household_id=hid).one().blob]


def _current(hid):
    return [KR.classify(b)[2] for b in _blobs(hid)]


def _read(hid):
    with session() as db:
        st = db.get(HouseholdState, hid)
        f = db.get(StoredFile, (hid, "f1"))
        m = db.query(MedicalId).filter_by(household_id=hid).one()
        return decrypt(st.blob), storage.unseal(f.blob), medid._open(m.blob), st.blob[:2], f.blob[:2], m.blob[:2]


def test_rotation_keeps_everything_readable_then_moves_it(monkeypatch):
    hid, state = _write()
    assert _current(hid) == [True] * 4
    # rotate: new key current, old key previous
    monkeypatch.setenv("DATA_KEY", K2)
    monkeypatch.setenv("DATA_KEY_PREV", K1)
    s, f, m, *_ = _read(hid)
    assert s == state and f == b"%PDF-report" and m == {"blood": "B+"}       # readable at every moment
    assert _current(hid) == [False] * 4                                         # on the previous key: not ready
    with session() as db:
        assert KR.status(db)["readyToRotate"] is False                         # so a second rotation is refused
    KR.tick(limit=100000)
    assert _current(hid) == [True] * 4
    # the old key can now be forgotten and nothing is lost
    monkeypatch.delenv("DATA_KEY_PREV")
    s, f, m, *_ = _read(hid)
    assert s == state and f == b"%PDF-report" and m == {"blood": "B+"}


def test_post_quantum_switch_moves_records_but_not_v1_only_formats(monkeypatch):
    hid, state = _write()
    monkeypatch.setenv("PQC_AT_REST", "1")
    KR.tick(limit=100000)
    s, f, m, sp, fp, mp = _read(hid)
    assert (sp, fp, mp) == (b"q1", b"q1", b"v1")       # records and files to ML-KEM; MedID keeps the format it reads
    assert s == state and f == b"%PDF-report" and m == {"blood": "B+"}
    assert _current(hid) == [True] * 4


def test_unknown_value_is_never_rewritten_and_blocks_rotation():
    hid, _ = _write()
    junk = b"v1" + secrets.token_bytes(60)
    with session() as db:
        db.get(HouseholdState, hid).blob = junk
    KR.tick(limit=100000)
    with session() as db:
        assert db.get(HouseholdState, hid).blob == junk
        st = KR.status(db)
    assert st["unknown"] >= 1 and st["readyToRotate"] is False and st["tables"].get("household_state.blob", 0) >= 1


def test_status_shows_no_key_material(monkeypatch):
    _write()
    with session() as db:
        out = KR.status(db)
    text = repr(out)
    assert K1 not in text and K1.upper() not in text
    assert out["rotateEveryDays"] == 90 and out["keyAgeDays"] >= 0
