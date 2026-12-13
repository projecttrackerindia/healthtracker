"""Fixes from the PR #82 review (11 Dec 2026).

* a payment that lands after the slot hold was released is booked again (slot free) or refunded (slot gone),
  never "Booked" for a visit that is not booked
* a refund Razorpay could not take is retried, and never paid twice when an earlier answer was lost
* a priority the patient declared is marked so; the desk confirms or clears it; the hall TV lists the next
  numbers in the order they will be called
* a cancelled booking cannot join the queue
* dispatch has one leased minute for the in-process loop, the scheduler and the standby

Run: python -m pytest -q tests/test_pr82_fixes.py
"""
import os
import sys
from datetime import datetime, timedelta

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_pr82_fixes.db"
sys.path.insert(0, os.path.dirname(__file__))
import test_op_booking as OB  # noqa: E402
import test_round7 as R  # noqa: E402
from api import opbook  # noqa: E402
from api.models import Appointment, Token  # noqa: E402

IST = OB.IST


def _paid_hold(f, sid, did, day, t, monkeypatch):
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "sec")
    a = OB._book(f, sid, did, day, t, payNow=True).json()
    assert a["status"] == "held", a
    return a["id"]


def _free_today(sid, did):
    """The first slot still bookable today, whatever the hour the suite runs at (CI runs on UTC): the doctor works
    all day here, so only the last half hour before midnight has none, and then the test is skipped."""
    import pytest
    from api.models import PartnerUser
    with R.DB.session() as db:
        d = db.get(PartnerUser, did)
        d.timings = {**{k: [["00:00", "23:50"]] for k in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")}, "room": "204", "leave": []}
    day = datetime.now(IST).strftime("%Y-%m-%d")
    j = R.family().get(f"/api/v1/doctors/{did}/slots?store={sid}").json()
    tm = next((x for x in j["days"] if x["date"] == day), None)
    times = [x["t"] for k in ("morning", "evening") for x in (tm or {}).get(k) or [] if x["free"]]  # past ones are not
    if not times:
        pytest.skip("no slot left today")
    return times[0]


def _fake_razorpay(monkeypatch, already=0, fail=False):
    calls = []
    from api import payments

    def refunded(pid):
        if fail:
            raise OSError("razorpay down")
        return already
    monkeypatch.setattr(payments, "refunded_paise", refunded)
    monkeypatch.setattr(payments, "refund", lambda pid, amount, notes=None: calls.append((pid, amount)) or {"id": "rfnd_1"})
    return calls


# ------------------------------------------------------------------------------------------------ late payments
def test_payment_after_the_hold_was_released_books_the_slot_again(monkeypatch):
    sid, d1, _, _, _ = OB._hospital()
    f = R.family()
    aid = _paid_hold(f, sid, d1, OB._tomorrow(), "11:00", monkeypatch)
    calls = _fake_razorpay(monkeypatch)
    with R.DB.session() as db:
        db.get(Appointment, aid).held_until = 1
        db.flush()
        opbook.tick(db)
        a = db.get(Appointment, aid)
        assert a.status == "cancelled" and a.note == opbook.RELEASED
        opbook.settle(db, a, "pay_late1")
        assert a.status == "confirmed" and a.pay == "paid" and a.note == "" and calls == []


def test_payment_after_the_slot_went_to_someone_else_is_refunded(monkeypatch):
    sid, d1, _, _, _ = OB._hospital()
    day = OB._tomorrow()
    aid = _paid_hold(R.family(), sid, d1, day, "11:10", monkeypatch)
    calls = _fake_razorpay(monkeypatch)
    with R.DB.session() as db:
        db.get(Appointment, aid).held_until = 1
        db.flush()
        opbook.tick(db)
    assert OB._book(R.family(), sid, d1, day, "11:10").json()["status"] in ("confirmed", "held")   # someone else takes it (app bookings pay online now)
    with R.DB.session() as db:
        a = db.get(Appointment, aid)
        opbook.settle(db, a, "pay_late2")
        assert a.status == "cancelled" and a.pay == "refunded" and a.refund == 600
    assert calls == [("pay_late2", 600)]


def test_payment_after_the_family_cancelled_is_refunded(monkeypatch):
    sid, d1, _, _, _ = OB._hospital()
    f = R.family()
    aid = _paid_hold(f, sid, d1, OB._tomorrow(), "11:30", monkeypatch)   # xx:20 and xx:50 are walk-in slots
    calls = _fake_razorpay(monkeypatch)
    assert f.post(f"/api/v1/appointments/{aid}/cancel").status_code == 200
    with R.DB.session() as db:
        a = db.get(Appointment, aid)
        opbook.settle(db, a, "pay_late3")
        assert a.status == "cancelled" and a.pay == "refunded"
        opbook.settle(db, a, "pay_late3")                       # the webhook and the redirect both arrive: once
    assert calls == [("pay_late3", 600)]


# ------------------------------------------------------------------------------------------------ refund retries
def test_a_stuck_refund_is_retried_and_never_paid_twice(monkeypatch):
    sid, d1, _, own, _ = OB._hospital()
    f = R.family()
    a = OB._book(f, sid, d1, OB._tomorrow(), "09:30").json()
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "sec")
    with R.DB.session() as db:
        x = db.get(Appointment, a["id"])
        x.pay, x.pay_ref, x.fee = "paid", "pay_stuck", 600
        _fake_razorpay(monkeypatch, fail=True)
        opbook.refund(db, x, 600, "test")
        assert x.pay == "refund_pending"
    # the desk sees it
    o = OB._owner(own)
    needs = o.get("/api/partner/hos/today").json()["needs"]
    assert any(n["kind"] == "refund" for n in needs)
    # Razorpay had in fact done it the first time: the retry sees that and pays nothing more
    calls = _fake_razorpay(monkeypatch, already=60000)
    with R.DB.session() as db:
        assert opbook.retry_refunds(db) >= 1
        assert db.get(Appointment, a["id"]).pay == "refunded"
    assert calls == []


# ------------------------------------------------------------------------------------------------ priority
def test_declared_priority_is_marked_confirmed_by_the_desk_and_tv_follows_call_order():
    sid, d1, _, own, board = OB._hospital()
    day = datetime.now(IST).strftime("%Y-%m-%d")
    o = OB._owner(own)
    w1 = o.post("/api/partner/queue/add", json={"store": sid, "doctor": d1, "member": "Walk In One"}).json()
    w2 = o.post("/api/partner/queue/add", json={"store": sid, "doctor": d1, "member": "Walk In Two"}).json()
    a = OB._book(R.family(), sid, d1, day, _free_today(sid, d1), priority="senior").json()
    from fastapi.testclient import TestClient
    import server
    k = TestClient(server.app)
    t = k.post(f"/api/kiosk/{board}/checkin", json={"code": a["passCode"]}).json()
    with R.DB.session() as db:
        tok = db.query(Token).filter_by(appt_id=a["id"]).one()
        assert tok.priority == "senior" and tok.priority_src == "self"
        tid = tok.id
    # the hall TV lists the senior first, as call_next will call them
    tv = k.get(f"/api/v1/board/{board}").json()
    row = next(x for x in tv["rooms"] if x["doctor"].startswith("Dr. Meena"))
    assert row["next"][:3] == [t["number"], w1["number"], w2["number"]]
    # the desk checks it: confirmed becomes the desk's; cleared drops them back into arrival order
    j = o.post(f"/api/partner/hos/tokens/{tid}/priority", json={"priority": "senior"}).json()
    assert j["priority"] == "senior" and j["prioritySrc"] == "desk"
    j = o.post(f"/api/partner/hos/tokens/{tid}/priority", json={"priority": ""}).json()
    assert j["priority"] == "" and j["prioritySrc"] == ""
    row = next(x for x in k.get(f"/api/v1/board/{board}").json()["rooms"] if x["doctor"].startswith("Dr. Meena"))
    assert row["next"][:3] == [w1["number"], w2["number"], t["number"]]
    # a desk walk-in given priority is the desk's from the start
    with R.DB.session() as db:
        assert db.get(Token, w1["id"]).priority_src == ""
    e = o.post("/api/partner/queue/add", json={"store": sid, "doctor": d1, "member": "Chest pain", "priority": "emergency"}).json()
    with R.DB.session() as db:
        assert db.get(Token, e["id"]).priority_src == "desk"


# ------------------------------------------------------------------------------------------------ queue join
def test_cancelled_booking_cannot_join_the_queue():
    sid, d1, _, _, _ = OB._hospital()
    f = R.family()
    a = OB._book(f, sid, d1, OB._tomorrow(), "10:00").json()          # the status is checked before the day
    assert f.post(f"/api/v1/appointments/{a['id']}/cancel").status_code == 200
    r = f.post("/api/v1/queue", json={"store": sid, "doctor": d1, "member": "Ravi", "appointment": a["id"]})
    assert r.status_code == 409 and "cancelled" in r.json()["detail"]


# ------------------------------------------------------------------------------------------------ dispatch minute
def test_dispatch_minute_runs_both_clocks_under_one_lease():
    from api import dispatch, tasks
    out = dispatch.run_minute(seconds=0)
    assert "moved" in out and isinstance(out["op"], dict) and "refunds" in out["op"]
    # Another instance holds the minute (set directly: the app's own in-process loop may hold it too while tests run)
    import time
    from api.db import session
    from api.models import TaskLock

    def hold(until):
        with session() as db:
            row = db.get(TaskLock, "dispatch") or TaskLock(name="dispatch", ran_at=0)
            row.holder, row.until = "another-instance", until
            db.merge(row)
    hold(int(time.time()) + 600)
    assert tasks._run("dispatch", 30, lambda: dispatch.run_minute(seconds=0))["skipped"]        # held: nobody else runs it
    hold(0)                                                                                       # its lease ran out
    r = tasks._run("dispatch", 30, lambda: dispatch.run_minute(seconds=0))
    assert r["ok"] is True and "skipped" not in r and "moved" in r["result"]
    assert ("dispatch", 150, 58) in tasks.STANDBY
