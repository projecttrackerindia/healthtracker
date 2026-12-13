"""Patients' phones on desk records are encrypted, and found again through a keyed index (13 Dec 2026).

Run: python -m pytest -q tests/test_phone_blind_index.py
"""
import os
import uuid

os.environ.setdefault("OTP_DEMO", "1")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_phone_blind_index.db"

from sqlalchemy import select, text  # noqa: E402

import server  # noqa: E402,F401
from api.db import Base, engine, session  # noqa: E402
from api.fieldcrypt import backfill_blind, blind  # noqa: E402
from api.models import CounterBill, LabVisit, Store, Token  # noqa: E402

Base.metadata.create_all(engine)


def test_blind_index_matches_any_spelling_of_the_number_and_hides_it():
    assert blind("+91 98400 12345") == blind("9840012345") == blind("098400-12345")
    assert blind("9840012345") != blind("9840012346") and "9840012345" not in blind("9840012345")
    assert blind("") == "" and blind("12") == ""


def test_desk_rows_store_the_phone_encrypted_and_are_found_by_the_index():
    with session() as db:
        st = Store(kind="hospital", name="H", city="Chennai", lat=13.0, lng=80.2)
        db.add(st)
        db.flush()
        sid = st.id
    with session() as db:
        db.add(LabVisit(store_id=sid, no=1, phone="9840012345", patient={"name": "A"}, tests=[], total=0))
        db.add(Token(store_id=sid, doctor_id="d", household_id="", phone="+91 98400 12345", day="", number=1))
        db.add(CounterBill(store_id=sid, no=1, lines=[], total=10, phone="9840012345"))
    with engine.connect() as cx:
        for t in ("lab_visits", "tokens", "counter_bills"):
            raw, ix = cx.execute(text(f"select phone, phone_ix from {t} where store_id=:s"), {"s": sid}).one()
            assert raw.startswith("e1:") and "98400" not in raw and ix == blind("9840012345"), t
    with session() as db:
        v = db.scalar(select(LabVisit).where(LabVisit.store_id == sid, LabVisit.phone_ix == blind("98400 12345")))
        assert v is not None and v.phone == "9840012345"
        assert db.scalar(select(Token).where(Token.store_id == sid, Token.phone_ix == blind("9840012345"))) is not None


def test_old_rows_get_their_index_filled():
    sid = "s" + uuid.uuid4().hex[:10]
    with engine.begin() as cx:
        cx.execute(text("insert into counter_bills (id, store_id, no, offline_id, lines, mrp_total, discount, total, tax, taxable, pay, phone, "
                        "household_id, by, cancelled, t, phone_ix) values (:i, :s, 1, '', '[]', 0, 0, 5, 0, 0, 'cash', '9123456780', '', '', 0, 1, '')"),
                   {"i": "cb" + uuid.uuid4().hex[:10], "s": sid})
    with session() as db:
        assert backfill_blind(db) >= 1
    with session() as db:
        b = db.scalar(select(CounterBill).where(CounterBill.store_id == sid))
        assert b.phone_ix == blind("9123456780") and b.phone == "9123456780"
