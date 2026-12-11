"""OP slot booking: real slots from the doctor's timings, instant booking, no double booking, pass check-in with
priority, move and cancel with refund rules, a doctor's leave, no-shows and ratings."""
import os
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_op_booking.db"
sys.path.insert(0, os.path.dirname(__file__))
import test_round7 as R  # noqa: E402
from api import opbook  # noqa: E402
from api.models import Appointment, PartnerUser, Store, Token  # noqa: E402
from api.security import hash_pw  # noqa: E402

IST = ZoneInfo("Asia/Kolkata")
ALL = [["08:00", "12:00"], ["16:00", "20:00"]]
WEEK = {k: ALL for k in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")}


def _tomorrow():
    return (datetime.now(IST) + timedelta(days=1)).strftime("%Y-%m-%d")


def _hospital():
    R.stores()
    with R.DB.session() as db:
        s = Store(kind="hospital", name="Lotus Hospital", city="Chennai", area="Anna Nagar", lat=13.08, lng=80.21, verified=True, board_token="k" * 24 + os.urandom(4).hex())
        db.add(s)
        db.flush()
        d1 = PartnerUser(store_id=s.id, email=f"d1{s.id}@x.in", name="Dr. Meena Raghavan", role="doctor", verified=True, specialty="Cardiology", fee=600,
                         timings={**WEEK, "room": "204", "leave": []}, pw_hash=hash_pw("Zq!8vB#2mLp@9xT"), must_change=False, pin_hash=hash_pw("782900"))
        d2 = PartnerUser(store_id=s.id, email=f"d2{s.id}@x.in", name="Dr. Arjun Rao", role="doctor", verified=True, specialty="Cardiology", fee=500,
                         timings={**WEEK, "room": "112", "leave": []}, pw_hash=hash_pw("Zq!8vB#2mLp@9xT"), must_change=False)
        own = PartnerUser(store_id=s.id, email=f"o{s.id}@x.in", name="Owner", role="owner", pw_hash=hash_pw("Zq!8vB#2mLp@9xT"), must_change=False)
        db.add_all([d1, d2, own])
        db.flush()
        return s.id, d1.id, d2.id, own.email, s.board_token


def _today(sid, did, n=2):
    """n bookable times today, whatever the hour the suite runs at. A fixed "19:40" turned red every evening after
    19:10 IST (nothing in the next half hour is bookable) and CI runs on UTC, so the doctor works all day here and
    the first free slots are used. Only the last half hour before midnight has none; the test is skipped then."""
    import pytest
    with R.DB.session() as db:
        d = db.get(PartnerUser, did)
        d.timings = {**{k: [["00:00", "23:50"]] for k in WEEK}, "room": d.timings.get("room", ""), "leave": []}
    day = datetime.now(IST).strftime("%Y-%m-%d")
    j = R.family().get(f"/api/v1/doctors/{did}/slots?store={sid}").json()
    tm = next((x for x in j["days"] if x["date"] == day), None) or {}
    times = [x["t"] for x in (tm.get("morning") or []) + (tm.get("evening") or []) if x["free"]]
    if len(times) < n:
        pytest.skip("not enough of today left to book")
    return times[:n]


def _owner(email):
    from fastapi.testclient import TestClient
    import server
    c = TestClient(server.app)
    assert c.post("/api/partner/login", json={"email": email, "password": "Zq!8vB#2mLp@9xT"}).status_code == 200
    return c


def _book(f, sid, did, date, t, **kw):
    return f.post("/api/v1/appointments", json={"store": sid, "doctorId": did, "member": "m1", "memberName": "Ravi Kumar", "date": date, "time": t, "why": "BP review", **kw})


def test_slots_come_from_timings_with_walkin_share_and_leave():
    sid, d1, _, _, _ = _hospital()
    f = R.family()
    day = _tomorrow()
    j = f.get(f"/api/v1/doctors/{d1}/slots?store={sid}").json()
    tm = next(x for x in j["days"] if x["date"] == day)
    times = [x["t"] for x in tm["morning"] + tm["evening"]]
    assert times[0] == "08:00" and "11:40" in times and "16:00" in times and "12:00" not in times
    assert "08:20" not in times                                    # every third slot stays for walk-ins (30%)
    assert tm["left"] == len(times) and j["instant"]
    with R.DB.session() as db:
        d = db.get(PartnerUser, d1)
        d.timings = {**d.timings, "leave": [day]}
    tm = next(x for x in f.get(f"/api/v1/doctors/{d1}/slots?store={sid}").json()["days"] if x["date"] == day)
    assert tm["leave"] and tm["left"] == 0


def test_instant_booking_no_double_and_pass_checkin_with_priority():
    sid, d1, _, own, _ = _hospital()
    f, g = R.family(), R.family()
    day = (datetime.now(IST)).strftime("%Y-%m-%d")
    late, other = _today(sid, d1)
    a = _book(f, sid, d1, day, late, priority="senior")
    assert a.status_code == 200, a.text
    a = a.json()
    assert a["status"] == "confirmed" and a["passCode"] and a["fee"] == 600 and a["pay"] == "desk" and a["priority"] == "senior"
    b = _book(g, sid, d1, day, late)
    assert b.status_code == 409                                     # the slot is gone
    assert _book(f, sid, d1, day, other).status_code == 409         # same person, same doctor, same day
    # a walk-in already waiting, then the senior checks in with the pass: the senior is called first
    o = _owner(own)
    w = o.post("/api/partner/queue/add", json={"store": sid, "doctor": d1, "member": "Walk In"})
    assert w.status_code == 200, w.text
    t = o.post("/api/partner/hos/pass", json={"code": a["passCode"].lower()})
    assert t.status_code == 200, t.text
    assert t.json()["priority"] == "senior" and t.json()["number"] == 2
    assert o.post("/api/partner/hos/pass", json={"code": "ZZZZZZ"}).status_code == 404
    nxt = o.post(f"/api/partner/queue/next?doctor={d1}").json()
    assert nxt["called"]["number"] == 2
    with R.DB.session() as db:
        assert db.get(Appointment, a["id"]).checked_in > 0


def test_signed_qr_pass_works_at_the_kiosk_and_rejects_forgery():
    sid, d1, _, _, kiosk = _hospital()
    f = R.family()
    day = datetime.now(IST).strftime("%Y-%m-%d")
    a = _book(f, sid, d1, day, _today(sid, d1, 1)[0]).json()
    with R.DB.session() as db:
        payload = opbook.pass_payload(db.get(Appointment, a["id"]))
    assert f.get(f"/api/v1/appointments/{a['id']}/pass.svg").headers["content-type"].startswith("image/svg")
    from fastapi.testclient import TestClient
    import server
    k = TestClient(server.app)
    assert k.post(f"/api/kiosk/{kiosk}/checkin", json={"code": payload[:-1] + ("0" if payload[-1] != "0" else "1")}).status_code == 404
    ok = k.post(f"/api/kiosk/{kiosk}/checkin", json={"code": payload})
    assert ok.status_code == 200, ok.text
    assert ok.json()["room"] == "204" and ok.json()["name"] == "Ravi"
    assert k.post(f"/api/kiosk/{kiosk}/checkin", json={"code": payload}).json()["number"] == ok.json()["number"]   # once


def test_move_and_cancel_refund_rules():
    sid, d1, _, _, _ = _hospital()
    f = R.family()
    day = _tomorrow()
    a = _book(f, sid, d1, day, "09:00").json()
    m = f.post(f"/api/v1/appointments/{a['id']}/move", json={"date": day, "time": "09:10"})
    assert m.status_code == 200 and m.json()["slotTime"] == "09:10"
    with R.DB.session() as db:
        x = db.get(Appointment, a["id"])
        x.pay, x.fee = "paid", 600
        s = db.get(Store, sid)
        t0 = opbook._epoch(day, "09:10")
        assert opbook.terms(x, s, t0 - 3 * 3600)["amount"] == 600
        assert opbook.terms(x, s, t0 - 3600)["amount"] == 300
        assert opbook.terms(x, s, t0 + 60)["amount"] == 0
    c = f.post(f"/api/v1/appointments/{a['id']}/cancel")
    assert c.status_code == 200 and c.json()["status"] == "cancelled" and c.json()["refund"] == 600


def test_leave_moves_bookings_to_another_doctor_or_refunds():
    sid, d1, d2, own, _ = _hospital()
    f, g = R.family(), R.family()
    day = _tomorrow()
    a = _book(f, sid, d1, day, "10:00").json()
    b = _book(g, sid, d1, day, "10:10").json()
    _book(R.family(), sid, d2, day, "10:10")                       # Dr Rao is already busy at 10:10
    o = _owner(own)
    chk = o.get(f"/api/partner/hos/leave/{d1}/{day}").json()
    assert len(chk["bookings"]) == 2 and chk["doctors"][0]["id"] == d2 and chk["doctors"][0]["fits"] == 1
    res = o.post(f"/api/partner/hos/leave/{d1}", json={"date": day, "to": d2}).json()
    assert res == {"moved": 1, "cancelled": 1}
    with R.DB.session() as db:
        assert db.get(Appointment, a["id"]).doctor_id == d2
        assert db.get(Appointment, b["id"]).status == "declined"


def test_paid_hold_released_no_show_and_rating():
    sid, d1, _, _, _ = _hospital()
    f = R.family()
    day = _tomorrow()
    os.environ["RAZORPAY_KEY_ID"], os.environ["RAZORPAY_KEY_SECRET"] = "rzp_test", "sec"
    try:
        a = _book(f, sid, d1, day, "11:00", payNow=True).json()
    finally:
        os.environ.pop("RAZORPAY_KEY_ID"), os.environ.pop("RAZORPAY_KEY_SECRET")
    assert a["status"] == "held" and a["pay"] == "due" and a["heldUntil"] > 0
    with R.DB.session() as db:
        db.get(Appointment, a["id"]).held_until = 1
        db.flush()
        opbook.tick(db)
        assert db.get(Appointment, a["id"]).status == "cancelled"
    # a booking an hour ago nobody checked in for: missed
    past = (datetime.now(IST) - timedelta(hours=1)).replace(minute=0)
    with R.DB.session() as db:
        h = db.query(Appointment).filter_by(id=a["id"]).one().household_id
        x = Appointment(household_id=h, store_id=sid, doctor_id=d1, doctor="Dr. Meena Raghavan", member_name="Ravi", status="confirmed",
                        slot_date=past.strftime("%Y-%m-%d"), slot_time=past.strftime("%H:%M"), date=past.strftime("%Y-%m-%d"), kind="visit")
        db.add(x)
        db.flush()
        xid = x.id
        opbook.tick(db)
        assert db.get(Appointment, xid).status == "missed"
        x = db.get(Appointment, xid)
        x.status, x.checked_in = "done", 1
    r = f.post(f"/api/v1/appointments/{xid}/rate", json={"stars": 5, "tags": ["Listened well"]})
    assert r.status_code == 200
    with R.DB.session() as db:
        assert db.get(PartnerUser, d1).rating == 5
