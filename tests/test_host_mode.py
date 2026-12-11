"""Host mode: shops and labs go online, orders ring them for 45 / 60 seconds, then the next best partner."""
import os
import sys

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_host_mode.db"
sys.path.insert(0, os.path.dirname(__file__))
import test_round7 as R  # noqa: E402
from api import host  # noqa: E402
from api.models import HostOffer, LabTest, Order, PartnerUser, Store, StoreItem  # noqa: E402

ADDR = {"label": "Home", "line1": "Flat 4", "line2": "Road 3", "pin": "500081", "lat": 17.4485, "lng": 78.3912}
ALWAYS = {"from": "00:00", "to": "23:59", "days": [0, 1, 2, 3, 4, 5, 6]}


def _shops():
    """Two pharmacies near the family: A (the family's choice) and B, 400 m further."""
    _, ph, _ = R.stores()
    with R.DB.session() as db:
        for x in db.query(Store).filter(Store.kind.in_(("pharmacy", "lab")), Store.id != ph).all():
            x.active = False                                  # each test starts with only its own partners
        a = db.get(Store, ph)
        a.delivery = True
        db.add(StoreItem(store_id=ph, sku="para500", name="Paracetamol", price=25, mrp=28, stock=9))
        b = Store(kind="pharmacy", name="MedPlus Hitech", city="Hyderabad", area="Hitech City", lat=17.452, lng=78.389, verified=True, delivery=True)
        db.add(b)
        db.flush()
        db.add(StoreItem(store_id=b.id, sku="para500", name="Paracetamol", price=25, mrp=28, stock=5))
        return ph, b.id


def _online(p, **kw):
    r = p.put("/api/partner/host/online", json={"online": True})
    assert r.status_code == 200, r.text
    body = {"autoAccept": 0, "ringAll": True, "radiusKm": 5, "busyAt": 6, "hours": ALWAYS}
    body.update(kw)
    r = p.put("/api/partner/host/settings", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _order(f, store):
    o = f.post("/api/v1/orders", json={"store": store, "kind": "medicine", "items": [{"sku": "para500", "qty": 1}], "member": "Priya K", "payment": "cod", "addr": ADDR})
    assert o.status_code == 200, o.text
    return o.json()["id"]


def test_online_shop_rings_45s_and_accepts():
    a_id, b_id = _shops()
    f, a = R.family(), R.admin()
    pa = R.partner(a, a_id)
    pg = _online(pa)
    assert pg["state"] == "online" and pg["window"] == 45 and pg["settings"]["since"] > 0
    oid = _order(f, a_id)
    beat = pa.post("/api/partner/host/beat").json()
    off = next(o for o in beat["offers"] if o["id"] == oid)
    assert 40 <= off["left"] <= 45 and off["window"] == 45 and off["receive"] < off["total"]
    r = pa.post(f"/api/partner/host/offers/{oid}/accept")
    assert r.status_code == 200 and r.json()["status"] == "checking"
    assert pa.post(f"/api/partner/host/offers/{oid}/accept").status_code == 409            # only once
    with R.DB.session() as db:
        ho = db.query(HostOffer).filter_by(order_id=oid).one()
        assert ho.outcome == "accepted" and ho.answered_at is not None and ho.window == 45
    lv = next(x for x in f.get("/api/v1/orders").json()["orders"] if x["id"] == oid)["live"]
    assert lv["phase"] == "accepted"


def test_offline_shop_is_skipped_and_decline_and_miss_move_on():
    a_id, b_id = _shops()
    f, a = R.family(), R.admin()
    pa, pb = R.partner(a, a_id), R.partner(a, b_id)
    _online(pa)
    pa.put("/api/partner/host/online", json={"online": False})
    _online(pb)
    oid = _order(f, a_id)                                   # the family chose A, but A is offline
    with R.DB.session() as db:
        o = db.get(Order, oid)
        assert o.store_id == b_id
        assert db.query(HostOffer).filter_by(order_id=oid, store_id=a_id).one().reason == "offline"
    # B declines with a reason: nobody else is online, so it goes to the Urban Health desk at once
    assert pb.post(f"/api/partner/host/offers/{oid}/decline", json={"reason": "no_stock"}).json()["ok"]
    with R.DB.session() as db:
        o = db.get(Order, oid)
        assert any(t.get("s") == "unclaimed" for t in o.timeline)
        assert db.query(HostOffer).filter_by(order_id=oid, store_id=b_id).one().reason == "no_stock"
    assert any(u["id"] == oid for u in a.get("/api/admin/dispatch").json()["unclaimed"])
    # a second order to B that nobody answers: after 45 s it moves on (A comes back online first)
    _online(pa)
    oid2 = _order(f, b_id)
    with R.DB.session() as db:
        db.get(Order, oid2).offered_at -= 46
        assert host.tick(db) == 1
        o = db.get(Order, oid2)
        assert o.store_id == a_id and o.tried == [b_id]
        assert db.query(HostOffer).filter_by(order_id=oid2, store_id=b_id).one().outcome == "missed"


def test_pause_close_today_busy_and_hours():
    a_id, _ = _shops()
    f, a = R.family(), R.admin()
    pa = R.partner(a, a_id)
    _online(pa)
    busy = _order(f, a_id)
    pa.post(f"/api/partner/host/offers/{busy}/accept")
    assert pa.post("/api/partner/host/pause", json={"minutes": 15}).json()["state"] == "paused"
    assert pa.post("/api/partner/host/pause", json={"minutes": 0}).json()["state"] == "online"
    pg = pa.post("/api/partner/host/pause", json={"today": True}).json()
    assert pg["state"] == "paused" and pg["settings"]["pausedUntil"] > host.now()
    pa.post("/api/partner/host/pause", json={"minutes": 0})
    with R.DB.session() as db:
        s = db.get(Store, a_id)
        s.host = {**s.host, "busyAt": 1}
    assert pa.get("/api/partner/host").json()["state"] == "busy"
    with R.DB.session() as db:
        s = db.get(Store, a_id)
        s.host = {**s.host, "busyAt": 6, "hours": {"from": "03:00", "to": "03:01", "days": [0]}}
        assert host.state(db, s) == "closed"


def test_auto_accept_under_limit_when_in_stock():
    a_id, _ = _shops()
    f, a = R.family(), R.admin()
    pa = R.partner(a, a_id)
    _online(pa, autoAccept=500)
    oid = _order(f, a_id)
    with R.DB.session() as db:
        o = db.get(Order, oid)
        assert o.status == "checking" and db.query(HostOffer).filter_by(order_id=oid).one().outcome == "auto"


def test_settings_need_owner_and_admin_sees_who_is_online():
    a_id, b_id = _shops()
    a = R.admin()
    pa = R.partner(a, a_id)
    _online(pa)
    with R.DB.session() as db:
        u = db.query(PartnerUser).filter_by(store_id=a_id).first()
        u.role = "staff"
    r = pa.put("/api/partner/host/settings", json={"autoAccept": 0})
    assert r.status_code == 403
    assert pa.post("/api/partner/host/pause", json={"minutes": 15}).status_code == 200    # staff can still pause
    live = a.get("/api/admin/host").json()
    row = next(p for p in live["partners"] if p["id"] == a_id)
    assert row["state"] == "paused" and "counts" in live
    assert next(p for p in live["partners"] if p["id"] == b_id)["state"] == "legacy"


def test_lab_booking_rings_60s_then_next_lab_with_the_same_tests():
    lab, _, _ = R.stores()
    f, a = R.family(), R.admin()
    with R.DB.session() as db:
        for x in db.query(Store).filter(Store.kind == "lab", Store.id != lab).all():
            x.active = False
        l2 = Store(kind="lab", name="Tenet Diagnostics", city="Hyderabad", area="Kondapur", lat=17.46, lng=78.37, home_collection=True, verified=True)
        db.add(l2)
        db.flush()
        db.add(LabTest(store_id=l2.id, code="hba1c", name="HbA1c", price=500, tat_hours=24))
        l2id = l2.id
    p1, p2 = R.partner(a, lab), R.partner(a, l2id)
    _online(p1)
    _online(p2)
    from api.routes import _slots
    slot = _slots()[5]
    o = f.post("/api/v1/orders", json={"store": lab, "kind": "lab", "items": [{"code": "hba1c"}], "member": "Ravi", "slot": slot, "addr": ADDR, "payment": "cod"})
    assert o.status_code == 200, o.text
    oid = o.json()["id"]
    off = next(x for x in p1.post("/api/partner/host/beat").json()["offers"] if x["id"] == oid)
    assert off["window"] == 60 and off["left"] > 50
    with R.DB.session() as db:
        db.get(Order, oid).offered_at -= 61
        host.tick(db)
        o2 = db.get(Order, oid)
        assert o2.store_id == l2id and o2.total == 450               # the family never pays more than they booked
    assert p2.post(f"/api/partner/host/offers/{oid}/accept").json()["status"] == "confirmed"


def test_ranking_prefers_quick_answerers():
    st_slow = {"rings": 10, "missed": 6, "declined": 0, "avgAnswer": 40}
    st_quick = {"rings": 10, "missed": 0, "declined": 0, "avgAnswer": 8}
    s = Store(kind="pharmacy", name="x", city="c", lat=0, lng=0, rating=0, rating_n=0)
    assert host.score(1.0, st_quick, s) < host.score(0.6, st_slow, s)
