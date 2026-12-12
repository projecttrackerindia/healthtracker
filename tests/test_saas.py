"""Urban Health as SaaS (11 Dec 2026): free for families, always; partners sign up themselves, start on a Daily trial,
pay monthly or yearly, and the admin runs prices, offers, payments and verification from one page."""
import os
import uuid

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_saas.db"

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
from api import db as DB, launch, saas  # noqa: E402
from api.models import AiJob, Store, StorePlan, now  # noqa: E402
import test_round7 as R  # noqa: E402

PW = "Zq!8vB#2mLp@9xT"
DAY = 86400


# ---- families: free, always, with a fair-use limit on AI reading ------------------------------------------------------
def test_free_for_families_always_by_default(monkeypatch):
    monkeypatch.delenv("FREE_UNTIL", raising=False)
    assert launch.always() and launch.free_now() and launch.until_ts() is None and launch.label() == ""
    assert launch.state() == {"free": True, "always": True, "until": None, "label": "", "fairUse": 20}
    assert "free for every family" in launch.free_words()
    monkeypatch.setenv("FREE_UNTIL", "2027-03-31")             # the old dated setting still works
    assert launch.label() == "31 March 2027" and not launch.always()
    monkeypatch.setenv("FREE_UNTIL", "")
    assert launch.free_now() is False and launch.state()["fairUse"] is None


def test_nothing_to_pay_for_and_fair_use(monkeypatch):
    monkeypatch.delenv("FREE_UNTIL", raising=False)
    monkeypatch.setenv("AI_FAIR_USE_MONTH", "2")
    f = R.family()
    r = f.post("/api/v1/subscribe", json={"plan": "family"})
    assert r.status_code == 400 and "free for every family" in r.json()["detail"]
    h = f.get("/api/v1/plans").json()
    assert h["launch"]["always"] is True and all(p["month"] == 0 for p in h["plans"])
    hid = f.get("/api/v1/hello").json()["id"] if f.get("/api/v1/hello").status_code == 200 else None
    from api import people
    with DB.session() as db:
        hh = hid or "hx" + uuid.uuid4().hex[:8]
        assert people.fair_use_spent(db, hh) is False
        db.add_all([AiJob(household_id=hh, kind="read", engine="claude") for _ in range(2)])
        db.flush()
        assert people.fair_use_spent(db, hh) is True          # the basic reader takes over; nothing is lost


# ---- partners: self-serve sign-up onto a trial --------------------------------------------------------------------------
def _signup(kind="pharmacy", email=None):
    TestClient(server.app).__enter__()
    c = TestClient(server.app)
    email = email or f"own{uuid.uuid4().hex[:6]}@shop.in"
    r = c.post("/api/v1/partner/signup/code", json={"email": email})
    assert r.status_code == 200, r.text
    body = {"flow": r.json()["flow"], "code": r.json()["demo"], "kind": kind, "name": "Sri Sai Medicals", "contact": "Lakshmi", "phone": "98400 12345",
            "email": email, "address": "12 2nd Avenue", "area": "Anna Nagar", "city": "Chennai", "pin": "600040", "lat": 13.085, "lng": 80.21,
            "licence": "TN-01-20B-1234", "gstin": "33ABCDE1234F1Z5", "password": PW, "accept": True}
    r = c.post("/api/v1/partner/signup", json=body)
    return c, email, r


def test_signup_is_working_in_minutes_but_hidden_until_verified():
    c, email, r = _signup()
    assert r.status_code == 200, r.text
    sid = r.json()["storeId"]
    with DB.session() as db:
        s = db.get(Store, sid)
        assert s.verified is False and s.active is True          # families do not see it yet
        p = db.get(StorePlan, sid)
        assert p.plan == "daily" and p.trial_until > now() + 89 * DAY and p.commission_free_until > now() + 179 * DAY
    assert c.post("/api/partner/login", json={"email": email, "password": PW}).status_code == 200
    b = c.get("/api/partner/billing").json()
    assert b["status"] == "trial" and b["daysLeft"] >= 89 and b["commission"] == 0.0 and b["verified"] is False
    assert b["quotes"]["daily"]["month"] == {"base": 499, "gst": 90, "total": 589, "months": 1}
    assert b["quotes"]["daily"]["year"]["base"] == 4999
    # the same email cannot sign up twice, and a wrong code does not make a store
    assert TestClient(server.app).post("/api/v1/partner/signup/code", json={"email": email}).status_code == 409


def test_signup_needs_licence_pin_and_a_strong_password():
    TestClient(server.app).__enter__()
    c = TestClient(server.app)
    email = f"own{uuid.uuid4().hex[:6]}@lab.in"
    fl = c.post("/api/v1/partner/signup/code", json={"email": email}).json()
    base = {"flow": fl["flow"], "code": fl["demo"], "kind": "lab", "name": "Nila Diagnostics", "phone": "9840012345", "email": email, "city": "Chennai",
            "lat": 13.0, "lng": 80.2, "licence": "NABL-1", "password": PW, "accept": True}
    assert c.post("/api/v1/partner/signup", json={**base, "licence": ""}).status_code == 400
    assert c.post("/api/v1/partner/signup", json={**base, "lat": None}).status_code == 400
    assert c.post("/api/v1/partner/signup", json={**base, "password": "password"}).status_code == 400
    assert c.post("/api/v1/partner/signup", json={**base, "code": "000000" if fl["demo"] != "000000" else "111111"}).status_code == 400
    assert c.post("/api/v1/partner/signup", json=base).status_code == 200


def test_clinic_pays_the_standard_price_and_hospital_its_own():
    _, _, r = _signup(kind="clinic")
    _, _, h = _signup(kind="hospital")
    with DB.session() as db:
        clinic, hosp = db.get(Store, r.json()["storeId"]), db.get(Store, h.json()["storeId"])
        assert clinic.kind == "hospital" and saas.price_kind(clinic) == "clinic" and saas.price_kind(hosp) == "hospital"
        cfg = saas.config(db)
        assert saas.quote(cfg, "clinic", "daily", "month")["base"] == 499
        assert saas.quote(cfg, "hospital", "daily", "year")["base"] == 14999
        assert saas.quote(cfg, "pharmacy", "group", "month", 3)["base"] == 499 + 2 * 399


# ---- paying, moving down, lapsing ------------------------------------------------------------------------------------
def test_pay_in_test_mode_runs_after_the_trial_and_issues_an_invoice(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.delenv("RAZORPAY_KEY_ID", raising=False)
    c, email, r = _signup()
    c.post("/api/partner/login", json={"email": email, "password": PW})
    before = c.get("/api/partner/billing").json()
    out = c.post("/api/partner/billing/checkout", json={"plan": "daily", "period": "year"})
    assert out.status_code == 200 and out.json()["action"] == "done", out.text
    inv = out.json()["invoice"]
    assert inv["number"].startswith("UHP-") and inv["total"] == 4999 + round(4999 * .18)
    assert inv["from"] >= before["trialUntil"] - 5                    # paying early never loses trial days
    b = c.get("/api/partner/billing").json()
    assert b["status"] == "active" and b["paidUntil"] > b["trialUntil"] + 360 * DAY       # paid, with the trial days kept in front
    page = c.get(f"/api/partner/billing/invoices/{inv['id']}")
    assert page.status_code == 200 and "Tax invoice" in page.text and inv["number"] in page.text
    # moving to Listed keeps the paid year
    m = c.post("/api/partner/billing/plan", json={"plan": "listed"}).json()
    assert m["billing"]["cancelAtEnd"] is True and m["billing"]["plan"] == "daily"


def test_production_without_a_gateway_waits_for_the_team(monkeypatch):
    monkeypatch.delenv("RAZORPAY_KEY_ID", raising=False)
    c, email, r = _signup()
    c.post("/api/partner/login", json={"email": email, "password": PW})
    a = R.admin()
    monkeypatch.setenv("APP_ENV", "production")      # after signing in: a production cookie is Secure, and this client is plain http
    out = c.post("/api/partner/billing/checkout", json={"plan": "daily", "period": "month"})
    assert out.status_code == 200, out.text
    out = out.json()
    assert out["action"] == "manual" and out["invoice"]["status"] == "pending"
    p = a.post(f"/api/admin/saas/stores/{r.json()['storeId']}/paid", json={"plan": "daily", "period": "month", "invoice": out["invoice"]["id"], "ref": "UTR 123456"})
    assert p.status_code == 200 and p.json()["invoice"]["status"] == "paid" and p.json()["invoice"]["provider"] == "manual"


def test_status_from_dates():
    cfg = dict(saas.DEFAULT)
    t = now()
    mk = lambda **k: StorePlan(store_id="x", plan=k.pop("plan", "daily"), **k)
    assert saas.status_of(None, cfg, t) == "free"
    assert saas.status_of(mk(plan="listed"), cfg, t) == "free"
    assert saas.status_of(mk(trial_until=t + DAY), cfg, t) == "trial"
    assert saas.status_of(mk(paid_until=t + DAY), cfg, t) == "active"
    assert saas.status_of(mk(paid_until=t - DAY), cfg, t) == "grace"
    assert saas.status_of(mk(paid_until=t - 30 * DAY), cfg, t) == "lapsed"


def test_only_the_owner_pays():
    c, email, r = _signup()
    a = R.admin()
    staff = a.post(f"/api/admin/stores/{r.json()['storeId']}/users", json={"email": f"st{uuid.uuid4().hex[:5]}@shop.in", "name": "Counter", "role": "staff"})
    assert staff.status_code == 200, staff.text
    s = TestClient(server.app)
    assert s.post("/api/partner/login", json={"email": staff.json()["email"], "password": staff.json()["tempPassword"]}).status_code == 200
    assert s.post("/api/partner/billing/checkout", json={"plan": "daily", "period": "month"}).status_code == 403


# ---- commission and the admin console ------------------------------------------------------------------------------------
def test_commission_offer_then_platform_rate_then_agreed(monkeypatch):
    from api.network import fee_for
    monkeypatch.delenv("PARTNER_FEE_PCT", raising=False)     # another test module sets the old 8% for its own figures
    c, email, r = _signup()
    sid = r.json()["storeId"]
    with DB.session() as db:
        s = db.get(Store, sid)
        assert fee_for(s) == 0.0                                  # launch offer
        db.get(StorePlan, sid).commission_free_until = now() - 1
        db.flush()
        assert fee_for(s) == 3.0                                  # the platform rate after it
        s.commission_pct = 5.0
        assert fee_for(s) == 5.0                                  # a rate agreed with this partner wins


def test_admin_runs_prices_offer_and_partners():
    _, _, r = _signup()
    sid = r.json()["storeId"]
    a = R.admin()
    o = a.get("/api/admin/saas").json()
    assert o["config"]["daily"] == {"month": 499, "year": 4999} and any(x["id"] == sid and x["status"] == "trial" for x in o["stores"])
    assert a.put("/api/admin/saas/config", json={"daily": {"month": 449, "year": 4499}, "commission": 2.5, "trialDays": 60}).status_code == 200
    assert TestClient(server.app).get("/api/v1/partner/pricing").json()["daily"]["month"] == 449
    assert a.put("/api/admin/saas/config", json={"commission": 90}).status_code == 400
    assert a.post(f"/api/admin/saas/stores/{sid}", json={"extendTrialDays": 30, "commission": 1.5}).status_code == 200
    assert a.post(f"/api/admin/saas/stores/{sid}/verify").status_code == 200
    with DB.session() as db:
        s = db.get(Store, sid)
        assert s.verified is True and s.commission_pct == 1.5 and db.get(StorePlan, sid).trial_until > now() + 115 * DAY
    with DB.session() as db:          # back to the built-in price list: other test modules share this database
        from api.models import Setting
        row = db.get(Setting, "saas")
        if row:
            db.delete(row)


def test_lapse_pass_moves_a_cancelled_store_to_listed():
    _, _, r = _signup()
    sid = r.json()["storeId"]
    with DB.session() as db:
        p = db.get(StorePlan, sid)
        p.paid_until, p.cancel_at_end, p.trial_until = now() - 10, True, None
        db.flush()
        assert saas.lapse_pass(db) >= 1 and db.get(StorePlan, sid).plan == "listed"
