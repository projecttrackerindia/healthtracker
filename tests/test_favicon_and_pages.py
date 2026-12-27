"""Google shows the Urban Health logo beside our results, and every public page is a good search result.

Until 12 Dec 2026 the pages linked only an inline data: favicon and /favicon.ico was a 404, so Google showed a blank
globe. Google takes the icon only from a crawlable file on the same host, linked with rel="icon" from the home page,
square and ideally a multiple of 48 px, and not blocked by robots.txt. These tests hold each of those, then check the
feature pages: one H1, a self canonical, unique titles and descriptions of a sensible length, and structured data that
parses and describes only what the page shows.

Run: python -m pytest -q tests/test_favicon_and_pages.py
"""
import io
import json
import os
import re

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_favicon_pages.db"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

import server  # noqa: E402
from api import seo  # noqa: E402

CANON = "urbanhealth.in"
ICONS = {"/favicon.ico": "image/x-icon", "/favicon.svg": "image/svg+xml", "/favicon-48x48.png": "image/png",
         "/favicon-96x96.png": "image/png", "/favicon-192x192.png": "image/png", "/apple-touch-icon.png": "image/png"}


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(server, "CANONICAL", CANON)
    monkeypatch.setenv("APP_ENV", "production")
    for k in ("GOOGLE_SITE_VERIFICATION", "BING_SITE_VERIFICATION", "ORG_SAME_AS"):
        monkeypatch.delenv(k, raising=False)
    with TestClient(server.app, base_url=f"https://{CANON}") as c:
        yield c


def _ld(html):
    return [json.loads(m) for m in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)]


def _nodes(blobs):
    for b in blobs:
        for n in (b if isinstance(b, list) else b.get("@graph", [b])):
            yield n


# ---------------------------------------------------------------- the favicon set

@pytest.mark.parametrize("path,ctype", ICONS.items())
def test_each_favicon_file_is_served_with_a_long_cache(live, path, ctype):
    r = live.get(path)
    assert r.status_code == 200, path
    assert r.headers["content-type"].startswith(ctype)
    assert "max-age=2592000" in r.headers["cache-control"]
    assert "noindex" not in r.headers.get("x-robots-tag", "")


@pytest.mark.parametrize("path,px", [("/favicon-48x48.png", 48), ("/favicon-96x96.png", 96), ("/favicon-192x192.png", 192),
                                     ("/apple-touch-icon.png", 180)])
def test_png_icons_are_square_at_their_stated_size(live, path, px):
    im = Image.open(io.BytesIO(live.get(path).content))
    assert im.size == (px, px)


def test_apple_touch_icon_is_full_bleed(live):
    """iOS rounds the corners itself; a transparent corner would show as black."""
    im = Image.open(io.BytesIO(live.get("/apple-touch-icon.png").content)).convert("RGBA")
    assert im.getpixel((0, 0))[3] == 255


def test_favicon_ico_holds_16_32_and_48(live):
    im = Image.open(io.BytesIO(live.get("/favicon.ico").content))
    assert {(16, 16), (32, 32), (48, 48)} <= set(im.ico.sizes())


def _allowed(robots: str, path: str) -> bool:
    """Google's rule: the longest matching path wins; on a tie, Allow wins."""
    best = (0, True)
    for ln in robots.splitlines():
        kind, _, rule = ln.partition(":")
        rule = rule.strip()
        if kind in ("Allow", "Disallow") and rule and path.startswith(rule):
            cand = (len(rule), kind == "Allow")
            if cand[0] > best[0] or (cand[0] == best[0] and cand[1]):
                best = cand
    return best[1]


def test_robots_does_not_block_the_icons_or_the_logo(live):
    """"Disallow: /app" once covered /apple-touch-icon.png too: a prefix rule matches more than it looks."""
    robots = live.get("/robots.txt").text
    for p in [*ICONS, "/apple-touch-icon-precomposed.png", "/brand/png/user-icon-512.png", "/brand/svg/user-logo.svg",
              "/s/img/og.png", "/manifest.webmanifest", "/a/inter.3100e775.woff2", *server.PUBLIC_PAGES]:
        assert _allowed(robots, p), p
    for p in ("/app", "/app/records", "/partner", "/admin", "/api/v2/me"):
        assert not _allowed(robots, p), p


def test_manifest_icons_resolve(live):
    for icon in live.get("/manifest.webmanifest").json()["icons"]:
        assert live.get("/" + icon["src"].lstrip("/")).status_code == 200, icon["src"]


PAGES_WITH_ICONS = [*server.PUBLIC_PAGES, "/tour/", "/app"]


@pytest.mark.parametrize("path", PAGES_WITH_ICONS)
def test_every_public_page_and_the_app_link_the_real_favicon(live, path):
    html = live.get(path).text
    head = html[:html.find("</head>")]
    assert '<link rel="icon" href="/favicon.ico" sizes="48x48">' in head, path
    assert '<link rel="apple-touch-icon" href="/apple-touch-icon.png">' in head, path
    assert not re.search(r'rel="icon"[^>]*href="data:', head), "an inline data: icon is invisible to Google"


def test_the_404_page_links_the_favicon_too(live):
    assert '/favicon.ico' in live.get("/no-such-page").text


# ---------------------------------------------------------------- the pages as search results

def _title(html):
    return re.search(r"<title>(.*?)</title>", html, re.S).group(1)


def _desc(html):
    return re.search(r'<meta name="description" content="([^"]*)"', html).group(1)


def test_titles_and_descriptions_are_unique_and_a_sensible_length(live):
    titles, descs = {}, {}
    for p in server.PUBLIC_PAGES:
        html = live.get(p).text
        t, d = _title(html), _desc(html)
        assert 20 <= len(t) <= 70, (p, t)
        assert 50 <= len(d) <= 170, (p, len(d))
        assert "Urban Health" in t, p
        titles.setdefault(t, p)
        descs.setdefault(d, p)
    assert len(titles) == len(server.PUBLIC_PAGES) and len(descs) == len(server.PUBLIC_PAGES)


@pytest.mark.parametrize("path", list(seo.PAGES))
def test_feature_page_basics(live, path):
    r = live.get(path)
    assert r.status_code == 200 and "noindex" not in r.text
    html = r.text
    assert len(re.findall(r"<h1[\s>]", html)) == 1
    assert f'<link rel="canonical" href="https://{CANON}{path}">' in html
    assert '<meta property="og:image" content="https://urbanhealth.in/s/img/og.png">' in html
    assert "<script src" not in html, "feature pages are plain HTML: fast on any phone"


@pytest.mark.parametrize("path", list(seo.PAGES))
def test_feature_page_snippet_fits_in_a_search_result(path):
    """docs/SEO.md: titles 50 to 60 characters and descriptions 140 to 160, so Google shows them whole."""
    p = seo.PAGES[path]
    assert 50 <= len(p["title"]) <= 60, (path, len(p["title"]))
    assert 140 <= len(p["desc"]) <= 160, (path, len(p["desc"]))


def test_footer_links_are_big_enough_to_tap():
    """Lighthouse target-size: stacked footer links need 24px of height on phones (13.5px text + padding)."""
    assert re.search(r"footer a\{[^}]*padding:4px 0", seo.CSS)


@pytest.mark.parametrize("path", list(seo.PAGES))
def test_feature_page_structured_data_matches_what_is_on_the_page(live, path):
    html = live.get(path).text
    nodes = list(_nodes(_ld(html)))
    types = {n["@type"] for n in nodes}
    assert {"WebPage", "BreadcrumbList", "FAQPage"} <= types
    faq = next(n for n in nodes if n["@type"] == "FAQPage")
    import html as _h
    for q in faq["mainEntity"]:
        assert f"<summary>{_h.escape(q['name'])}</summary>" in html, "FAQ markup only for questions shown on the page"
    crumbs = next(n for n in nodes if n["@type"] == "BreadcrumbList")["itemListElement"]
    assert crumbs[-1]["item"] == f"https://{CANON}{path}"
    blob = json.dumps(nodes)
    for forbidden in ("aggregateRating", "ratingValue", "reviewCount", "offers", "price"):
        assert forbidden not in blob


def test_home_links_every_feature_page(live):
    html = live.get("/").text
    for p in seo.PAGES:
        assert f'href="{p}"' in html, p


def test_feature_pages_link_each_other_and_only_to_pages_that_exist(live):
    for p in seo.PAGES:
        for href in set(re.findall(r'href="(/[^"#?]*)', live.get(p).text)):
            if href.startswith(("/app", "/partner", "/a/", "/brand/", "/favicon", "/apple-touch")):
                continue
            assert live.get(href).status_code == 200, (p, href)


def test_home_structured_data_names_the_company_truthfully(live):
    org = next(n for n in _nodes(_ld(live.get("/").text)) if n["@type"] == "Organization")
    assert org["logo"].startswith(f"https://{CANON}/") and live.get(org["logo"].replace(f"https://{CANON}", "")).status_code == 200
    assert org["address"]["addressLocality"] == "Chennai" and org["address"]["addressCountry"] == "IN"
    assert "streetAddress" not in org["address"], "no street address until one is published"
    assert any(c.get("email") == server.LEGAL["SUPPORT_EMAIL"] for c in org["contactPoint"])
    assert "sameAs" not in org, "no profiles listed until they exist (ORG_SAME_AS)"


def test_bag_page_faq_markup_is_the_visible_questions(live):
    html = live.get("/hospital-bag").text
    faq = next(n for n in _nodes(_ld(html)) if n["@type"] == "FAQPage")
    assert faq["mainEntity"] and all(f"<summary>{q['name']}</summary>" in html for q in faq["mainEntity"])


def test_partner_list_pages_carry_icons_and_breadcrumbs():
    """api/public_pages.py renders partner pages from the same helper; check the helper directly."""
    from api import public_pages
    from starlette.requests import Request
    req = Request({"type": "http", "method": "GET", "path": "/", "headers": [(b"host", CANON.encode())], "scheme": "https",
                   "query_string": b"", "server": (CANON, 443)})
    ld = [{"@type": "ItemList"}, public_pages.crumbs("https://x", [("Urban Health", "/"), ("Labs in Chennai", "/labs/chennai")])]
    html = public_pages.page(req, "t", "d", "<p></p>", ld, "/labs/chennai").body.decode()
    assert "/favicon.ico" in html and '"BreadcrumbList"' in html and "og:image" in html


# ---------------------------------------------------------------- Search Console / Bing verification, sameAs

def test_no_verification_tag_unless_configured(live):
    assert "google-site-verification" not in live.get("/").text


def test_verification_tags_and_same_as_when_configured(live, monkeypatch):
    monkeypatch.setenv("GOOGLE_SITE_VERIFICATION", "AbC123_def-456ghi")
    monkeypatch.setenv("BING_SITE_VERIFICATION", "0123456789ABCDEF0123456789ABCDEF")
    monkeypatch.setenv("ORG_SAME_AS", "https://www.instagram.com/example, not-a-url")
    html = live.get("/").text
    head = html[:html.find("</head>")]
    assert '<meta name="google-site-verification" content="AbC123_def-456ghi">' in head
    assert '<meta name="msvalidate.01" content="0123456789ABCDEF0123456789ABCDEF">' in head
    org = next(n for n in _nodes(_ld(html)) if n["@type"] == "Organization")
    assert org["sameAs"] == ["https://www.instagram.com/example"]


def test_a_verification_value_cannot_inject_markup(live, monkeypatch):
    monkeypatch.setenv("GOOGLE_SITE_VERIFICATION", '"><script>alert(1)</script>')
    html = live.get("/").text
    assert "alert(1)" not in html and "google-site-verification" not in html


def test_share_image_is_1200_by_630():
    im = Image.open(server.SITE / "img" / "og.png")
    assert im.size == (1200, 630)


@pytest.mark.parametrize("path", list(seo.PAGES))
def test_feature_page_date_modified_is_that_pages_own_date(live, path):
    """Rewriting one feature page must not move the date of the others: each page's dateModified is its own."""
    page = next(n for n in _nodes(_ld(live.get(path).text)) if n["@type"] == "WebPage")
    assert page["dateModified"] == seo.page_updated(path) == seo.PAGES[path].get("updated", seo.UPDATED)
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", page["dateModified"])
