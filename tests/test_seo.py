"""The site has to be findable, and findable exactly once.

The app answers on two addresses: urbanhealth.in and the Cloud Run URL it is actually deployed to. Both serve
identical HTML. If a crawler reaches the Cloud Run one, Google ends up holding two copies of the same site and
picks a winner on its own — usually the one it found first, which is the ugly one. So everything here is really
one rule checked from several angles: only the canonical host is allowed into an index.

The structured-data test is a different kind of guard. Invented review counts and prices are the quickest way to
earn a manual action, and they are tempting to add because they make a search result look busier. This asserts
they are absent.

Run: python -m pytest -q tests/test_seo.py
"""
import json
import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_seo.db"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402

CANON = "urbanhealth.in"
ROOT = Path(server.__file__).resolve().parent


@pytest.fixture
def live(monkeypatch):
    """The app as it answers in production, on the canonical host."""
    monkeypatch.setattr(server, "CANONICAL", CANON)
    monkeypatch.setenv("APP_ENV", "production")
    with TestClient(server.app, base_url=f"https://{CANON}") as c:
        yield c


@pytest.fixture
def other(monkeypatch):
    """The same app answering on the Cloud Run address."""
    monkeypatch.setattr(server, "CANONICAL", CANON)
    monkeypatch.setenv("APP_ENV", "production")
    with TestClient(server.app, base_url="https://tht-88456779070.asia-south1.run.app") as c:
        yield c


# ---------------------------------------------------------------- robots.txt

def test_robots_on_the_real_address_points_at_the_sitemap(live):
    r = live.get("/robots.txt")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain")
    assert f"Sitemap: https://{CANON}/sitemap.xml" in r.text


def test_robots_keeps_crawlers_out_of_every_signed_in_surface(live):
    body = live.get("/robots.txt").text
    for path in ("/app", "/partner", "/admin", "/counter", "/api/"):
        assert f"Disallow: {path}" in body, path


def test_robots_blocks_the_paths_that_serve_the_landing_html_again(live):
    """/signin, /signup, /reset and /join/<token> all return the landing page — duplicate content."""
    body = live.get("/robots.txt").text
    for path in ("/signin", "/signup", "/reset", "/join/"):
        assert f"Disallow: {path}" in body, path


def test_the_cloud_run_address_is_closed_to_crawlers_completely(other):
    body = other.get("/robots.txt").text
    assert body.strip() == "User-agent: *\nDisallow: /"
    assert "Sitemap" not in body


def test_a_non_production_environment_is_closed_too(monkeypatch):
    monkeypatch.setattr(server, "CANONICAL", CANON)
    monkeypatch.setenv("APP_ENV", "staging")
    with TestClient(server.app, base_url=f"https://{CANON}") as c:
        assert "Disallow: /" in c.get("/robots.txt").text
        assert "Sitemap" not in c.get("/robots.txt").text


# ---------------------------------------------------------------- X-Robots-Tag

def test_the_cloud_run_address_sends_noindex_on_the_page_itself(other):
    """robots.txt only stops a crawl. A page already in the index needs the header to fall out of it."""
    assert "noindex" in other.get("/").headers.get("X-Robots-Tag", "")


def test_the_real_address_does_not_send_noindex(live):
    assert "noindex" not in live.get("/").headers.get("X-Robots-Tag", "")


# ---------------------------------------------------------------- sitemap.xml

def test_the_sitemap_is_well_formed_and_lists_the_public_pages(live):
    r = live.get("/sitemap.xml")
    assert r.status_code == 200
    root = ET.fromstring(r.text)
    ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    locs = [e.text for e in root.findall(".//s:loc", ns)]
    assert locs[:6] == [f"https://{CANON}/", f"https://{CANON}/hospital-bag", f"https://{CANON}/hospital-bag/policies", f"https://{CANON}/privacy", f"https://{CANON}/terms", f"https://{CANON}/delete-account"]
    # then the feature pages, then any live partner's public page or its city/area list
    n = len(server.PUBLIC_PAGES)
    assert locs[6:n] == [f"https://{CANON}{p}" for p in server._seo.PAGES]
    assert all(re.match(rf"https://{re.escape(CANON)}/(labs|pharmacies|hospitals)/", u) for u in locs[n:])


def test_every_page_in_the_sitemap_actually_answers(live):
    root = ET.fromstring(live.get("/sitemap.xml").text)
    ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    for loc in [e.text for e in root.findall(".//s:loc", ns)]:
        path = loc.replace(f"https://{CANON}", "") or "/"
        assert live.get(path).status_code == 200, path


def test_lastmod_is_the_hand_kept_date_never_the_build_date(live):
    """Inside the image every file's mtime is the build day, so a file-time lastmod would move on every deploy and teach
    Google to ignore the field. lastmod comes only from server.PAGE_UPDATED, written by hand when a page's words change."""
    body = live.get("/sitemap.xml").text
    for loc, mod in re.findall(r"<loc>([^<]+)</loc><lastmod>([^<]+)</lastmod>", body):
        path = loc.replace(f"https://{CANON}", "") or "/"
        assert server.PAGE_UPDATED[path] == mod and re.fullmatch(r"\d{4}-\d{2}-\d{2}", mod), path
    assert body.count("<lastmod>") == len(server.PUBLIC_PAGES)
    assert live.get("/sitemap.xml").text == body     # stable across calls


def test_robots_lets_google_fetch_what_public_pages_load(live):
    body = live.get("/robots.txt").text
    for p in ("/s/home/", "/s/img/", "/s/fonts/"):
        assert f"Allow: {p}" in body or "Disallow: /\n" in body


def test_hashed_files_are_cached_for_a_year(live):
    import glob, os
    name = os.path.basename(sorted(glob.glob(str(server.SITE / "home" / "m" / "*.glb")))[0])
    r = live.get(f"/s/home/m/{name}")
    assert r.status_code == 200 and "immutable" in r.headers["cache-control"]
    assert "immutable" not in live.get("/s/home/index.html").headers.get("cache-control", "")


def test_the_sitemap_never_advertises_a_blocked_path(live):
    locs = re.findall(r"<loc>([^<]+)</loc>", live.get("/sitemap.xml").text)
    for loc in locs:
        path = loc.replace(f"https://{CANON}", "") or "/"
        assert not any(path.startswith(b) for b in server.CRAWL_BLOCKED if b != "/"), path


# ---------------------------------------------------------------- the pages themselves

@pytest.mark.parametrize("path,expected", [
    ("/", f"https://{CANON}/"),
    ("/privacy", f"https://{CANON}/privacy"),
    ("/terms", f"https://{CANON}/terms"),
])
def test_each_public_page_names_its_own_canonical(live, path, expected):
    html = live.get(path).text
    assert f'<link rel="canonical" href="{expected}">' in html


def test_the_old_sign_in_paths_hand_over_to_the_app(live):
    """Sign-in lives in the app now; /signin, /signup and /reset redirect there instead of serving a copy of a page."""
    for path, want in (("/signin", "/app"), ("/signup", "/app?auth=signup"), ("/reset", "/app?auth=reset"),
                       ("/signin?idle=1", "/app?idle=1")):
        r = live.get(path, follow_redirects=False)
        assert r.status_code == 302 and r.headers["location"] == want, path


def test_unknown_paths_are_a_real_404_not_the_old_landing(live):
    r = live.get("/no-such-page")
    assert r.status_code == 404 and "This page isn" in r.text and "noindex" in r.text


def test_the_share_image_is_absolute_and_present(live):
    html = live.get("/").text
    m = re.search(r'<meta property="og:image" content="([^"]+)"', html)
    assert m, "no og:image"
    assert m.group(1).startswith("https://"), "a relative og:image does not render on most platforms"
    assert (ROOT / "site" / "img" / "og.png").exists()


def test_the_share_image_is_the_size_the_platforms_want(live):
    html = live.get("/").text
    assert '<meta property="og:image:width" content="1200">' in html
    assert '<meta property="og:image:height" content="630">' in html


# ---------------------------------------------------------------- structured data

def _ld(html):
    m = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
    assert m, "no JSON-LD on the landing page"
    return json.loads(m.group(1))


def test_the_structured_data_parses(live):
    g = _ld(live.get("/").text)
    assert g["@context"] == "https://schema.org"
    assert {n["@type"] for n in g["@graph"]} == {"Organization", "WebSite", "SoftwareApplication"}


def test_the_structured_data_claims_no_ratings_and_no_price(live):
    """There are no reviews and no published price yet. Inventing either is what earns a manual action."""
    blob = json.dumps(_ld(live.get("/").text))
    for forbidden in ("aggregateRating", "ratingValue", "reviewCount", "offers", "price"):
        assert forbidden not in blob, forbidden


def test_the_structured_data_uses_the_canonical_address_throughout(live):
    blob = json.dumps(_ld(live.get("/").text))
    assert "run.app" not in blob
    assert blob.count(f"https://{CANON}") >= 4


# ---------------------------------------------------------------- security.txt

def test_security_txt_is_absent_until_there_is_a_mailbox_behind_it(live, monkeypatch):
    """A contact address that bounces is worse than no file: the finder usually gives up instead of retrying."""
    monkeypatch.delenv("SECURITY_EMAIL", raising=False)
    monkeypatch.delenv("SUPPORT_EMAIL", raising=False)
    assert live.get("/.well-known/security.txt").status_code == 404


def test_security_txt_is_valid_when_configured(live, monkeypatch):
    monkeypatch.setenv("SECURITY_EMAIL", "security@urbanhealth.in")
    r = live.get("/.well-known/security.txt")
    assert r.status_code == 200
    assert "Contact: mailto:security@urbanhealth.in" in r.text
    assert f"Canonical: https://{CANON}/.well-known/security.txt" in r.text
    expires = re.search(r"Expires: (\S+)", r.text).group(1)
    from datetime import datetime as _dt, timezone as _tz
    assert _dt.fromisoformat(expires.replace("Z", "+00:00")) > _dt.now(_tz.utc), "an expired security.txt is invalid"


def test_security_txt_falls_back_to_the_support_address(live, monkeypatch):
    monkeypatch.delenv("SECURITY_EMAIL", raising=False)
    monkeypatch.setenv("SUPPORT_EMAIL", "support@urbanhealth.in")
    assert "mailto:support@urbanhealth.in" in live.get("/.well-known/security.txt").text
