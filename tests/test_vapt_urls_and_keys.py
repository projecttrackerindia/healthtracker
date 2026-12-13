"""VAPT, 13 Dec 2026: no personal data in web addresses, a strict transport policy, and the encryption key status
open to the owner only.

Run: python -m pytest -q tests/test_vapt_urls_and_keys.py
"""
import os
import re
from pathlib import Path

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ.setdefault("DATABASE_URL", "sqlite:///./data/test_vapt_urls.db")

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402

ROOT = Path(server.__file__).resolve().parent
FRONT = ["web/uh.html", "web/pdesk.js", "partner/index.html", "admin/index.html", "tech/index.html"]
PERSONAL = re.compile(r"[?&](phone|mobile|email|dob|aadhaar|abha|otp|password|diagnosis)=", re.I)


def test_front_end_never_puts_personal_data_in_a_web_address():
    hits = []
    for f in FRONT:
        p = ROOT / f
        if not p.exists():
            continue
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if PERSONAL.search(line) and "api(" in line:
                hits.append(f"{f}:{n}")
    assert not hits, "Send these in a POST body, not the address: " + ", ".join(hits)


def test_phone_lookups_refuse_get():
    c = TestClient(server.app)
    for path in ("/api/partner/desk/customer?phone=9444018123", "/api/partner/lab/patient?phone=9444018123"):
        assert c.get(path).status_code in (401, 404, 405)


def test_transport_and_framing_headers():
    r = TestClient(server.app).get("/healthz")
    h = {k.lower(): v for k, v in r.headers.items()}
    assert "max-age=63072000" in h.get("strict-transport-security", "") and "preload" in h["strict-transport-security"]
    assert "frame-ancestors 'none'" in h.get("content-security-policy", "")
    assert h.get("x-content-type-options") == "nosniff"


def test_key_status_is_owner_only():
    assert TestClient(server.app).get("/api/admin/security/keys").status_code == 401


def test_access_log_drops_query_strings_and_referer():
    caddy = (ROOT / "deploy" / "vm" / "Caddyfile").read_text(encoding="utf-8")
    assert 'request>uri regexp "\\?.*$"' in caddy and "request>headers>Referer delete" in caddy


def test_first_admin_password_is_never_logged():
    src = (ROOT / "api" / "seed.py").read_text(encoding="utf-8")
    assert "{pw}" not in src.split("def seed_admin", 1)[1].split("def ", 1)[0]
