"""SOS emails family contacts who have their own login (9 Dec 2026).

The live check found that the app never sent an email address for emergency contacts, so the one channel the server can
drive by itself (email) never fired for them. Now a contact who is in the family with a verified login is emailed there,
matched by phone, else by a unique first name; a contact may also carry their own email.

Run: python -m pytest -q tests/test_sos_family_email.py
"""
import json
import os
import uuid
from pathlib import Path

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_sosfamily.db"

import server  # noqa: E402,F401
from api import sos  # noqa: E402
from api.db import Base, SessionLocal, engine  # noqa: E402
from api.family import encrypt  # noqa: E402
from api.models import Person, User  # noqa: E402

Base.metadata.create_all(engine)
WEB = Path(__file__).resolve().parents[1] / "web"


def _family(db, hid):
    tag = uuid.uuid4().hex[:6]
    u = User(name="Prasanna", email=f"prasanna.{tag}@example.com", email_verified=True, phone="+9198" + str(uuid.uuid4().int)[:8])
    u2 = User(name="Ravi", email=f"ravi.{tag}@example.com", email_verified=False)
    db.add_all([u, u2]); db.flush()
    db.add_all([Person(household_id=hid, owner_user=u.id, name="Prasanna", blob=encrypt({})),
                Person(household_id=hid, owner_user=u2.id, name="Ravi", blob=encrypt({})),
                Person(household_id=hid, owner_user=None, name="Baby Krishna", blob=encrypt({}))])
    db.flush()
    return u, u2


def test_family_contact_with_a_login_is_emailed_by_phone_or_name():
    db = SessionLocal()
    try:
        hid = "h" + uuid.uuid4().hex[:12]
        u, u2 = _family(db, hid)
        out = sos.fill_family_emails(db, hid, [
            {"n": "Prasanna", "ph": u.phone[-10:], "em": ""},       # by phone
            {"n": "Prasanna D", "ph": "9000000000", "em": ""},     # by unique first name
            {"n": "Ravi", "ph": "9111111111", "em": ""},           # login not verified: never guessed
            {"n": "Amma", "ph": "9222222222", "em": ""},           # not in the family
            {"n": "Doctor", "ph": "9333333333", "em": "dr@example.com"}])  # own email kept
        assert [c["em"] for c in out] == [u.email, u.email, "", "", "dr@example.com"]
        other = sos.fill_family_emails(db, "h-other", [{"n": "Prasanna", "ph": u.phone[-10:], "em": ""}])
        assert other[0]["em"] == "", "never reach into another family"
    finally:
        db.rollback(); db.close()


def test_app_sends_contact_emails_and_explains_what_sos_does():
    uh = (WEB / "uh.html").read_text(encoding="utf-8")
    assert "contacts:SOSC.map(x=>({n:x.name,ph:x.phone,em:x.email||''})" in uh
    assert 'name="email" type="email"' in uh and "Email (optional)" in uh
    assert "Urban Health emails your location and Medical ID to every contact with an email" in uh
    assert "SOS calls the first contact" not in uh, "the old line promised a call the app does not place"
    for lang in ("te", "ta", "hi"):
        assert "When you hold SOS, Urban Health emails" in (WEB / "i18n" / f"{lang}.js").read_text(encoding="utf-8")
    src = (Path(__file__).resolve().parents[1] / "api" / "sos.py").read_text(encoding="utf-8")
    assert '"contacts": fill_family_emails(db, h.id,' in src
