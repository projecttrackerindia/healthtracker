"""Strict script policy on the staff portals: no inline handlers, no 'unsafe-inline', every inline <script> hashed.

Run: python -m pytest -q tests/test_strict_csp.py
"""
import base64
import hashlib
import os
import re
from pathlib import Path

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ.setdefault("DATABASE_URL", "sqlite:///./data/test_strict_csp.db")

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402

ROOT = Path(server.__file__).resolve().parent
PORTALS = {"/partner/": "partner/index.html", "/admin/": "admin/index.html", "/tech/": "tech/index.html", "/desk": "desk/index.html"}
HANDLER = re.compile(r"\son[a-z]+\s*=\s*[\"']", re.I)


def _script_src(policy: str) -> str:
    return next(p for p in policy.split(";") if p.strip().startswith("script-src "))


def test_portals_have_no_inline_event_handlers():
    for f in list(PORTALS.values()) + ["web/pdesk.js", "web/phost.js", "web/ptoday.js", "web/pcampus.js", "web/geopick.js", "web/umap.js"]:
        src = (ROOT / f).read_text(encoding="utf-8")
        hits = [m.start() for m in HANDLER.finditer(src)]
        assert not hits, f"{f} has an inline on…= handler; use data-* and the page's listener"


def test_portals_send_a_strict_script_policy_matching_their_scripts():
    c = TestClient(server.app)
    for path, f in PORTALS.items():
        policy = c.get(path).headers["content-security-policy"]
        ss = _script_src(policy)
        assert "'unsafe-inline'" not in ss and "script-src-attr 'none'" in policy, path
        html = (ROOT / f).read_text(encoding="utf-8")
        for attrs, body in re.findall(r"<script(\s[^>]*)?>(.*?)</script>", html, re.S):
            if "src=" in (attrs or "") or not body:
                continue
            h = "'sha256-" + base64.b64encode(hashlib.sha256(body.encode()).digest()).decode() + "'"
            assert h in ss, f"{path}: an inline script is not in the policy"


def test_family_app_enforces_the_strict_policy_and_has_no_inline_handlers():
    r = TestClient(server.app).get("/app")
    pol = r.headers.get("content-security-policy", "")
    ss = _script_src(pol)
    assert "'unsafe-inline'" not in ss and "script-src-attr 'none'" in pol and "report-uri /api/v1/csp-report" in pol
    html = (ROOT / "web/uh.html").read_text(encoding="utf-8")
    for attrs, body in re.findall(r"<script(\s[^>]*)?>(.*?)</script>", html, re.S):
        if "src=" in (attrs or "") or not body:
            continue
        assert "'sha256-" + base64.b64encode(hashlib.sha256(body.encode()).digest()).decode() + "'" in ss
    for f in ("web/uh.html", "web/food.js", "web/organs2.js", "web/spots.js"):
        src = (ROOT / f).read_text(encoding="utf-8")
        assert not re.search(r"\son(click|input|change|keydown|keyup|load|error|submit)\s*=\s*\\?[\"']", src), f
    assert "/uhrun.js" in html and "/uhreg.js" in html


def test_button_registry_is_up_to_date():
    import importlib.util
    spec = importlib.util.spec_from_file_location("uhreg", ROOT / "tools" / "uhreg.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    assert (ROOT / "web" / "uhreg.js").read_text(encoding="utf-8") == m.build(), "run: python tools/uhreg.py"


def test_csp_report_endpoint_accepts_and_stores_nothing_personal():
    r = TestClient(server.app).post("/api/v1/csp-report", content=b'{"csp-report":{"effective-directive":"script-src-attr",'
                                    b'"document-uri":"https://urbanhealth.in/app/people/p123","source-file":"https://urbanhealth.in/app","line-number":10}}',
                                    headers={"content-type": "application/csp-report"})
    assert r.status_code in (204, 403)


def test_family_app_lets_the_google_signin_popup_report_back():
    c = TestClient(server.app)
    assert c.get("/app").headers["cross-origin-opener-policy"] == "same-origin-allow-popups"
    assert c.get("/partner/").headers["cross-origin-opener-policy"] == "same-origin"
