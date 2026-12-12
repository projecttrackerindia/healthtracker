"""Maps everywhere (Dec 2026): one map module (web/umap.js) on every screen that shows a place, road routes for the
tracking maps from our server, the Maps JavaScript API allowed by the CSP and nothing wider, and the OpenStreetMap
fallback when no key is set.

Run: python -m pytest -q tests/test_maps.py
"""
import json
import os
import re
import urllib.error
from pathlib import Path

import pytest

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_maps.db"

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
from api import booking, places, sos  # noqa: E402
from api.db import SessionLocal  # noqa: E402
from api.models import Store  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
H = {"x-tht": "1"}


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in ("GOOGLE_MAPS_KEY", "GOOGLE_MAPS_SERVER_KEY", "GOOGLE_MAPS_MAP_ID"):
        monkeypatch.delenv(k, raising=False)
    places._CACHE.clear()
    places._ROUTES.update(off_until=0.0, why="")
    booking._GEO.clear()
    yield
    places._CACHE.clear()
    places._ROUTES.update(off_until=0.0, why="")
    booking._GEO.clear()


def client():
    return TestClient(server.app)


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


# ---------------------------------------------------------------- config
def test_config_says_osm_without_a_key_and_google_with_one(monkeypatch):
    c = client()
    m = c.get("/api/v1/config", headers=H).json()["maps"]
    assert m["provider"] == "osm" and m["key"] == "" and m["mapId"] == ""
    monkeypatch.setenv("GOOGLE_MAPS_KEY", "browser-key")
    monkeypatch.setenv("GOOGLE_MAPS_MAP_ID", "abc123")
    m = c.get("/api/v1/config", headers=H).json()["maps"]
    assert m == {"provider": "google", "key": "browser-key", "mapId": "abc123"}


def test_the_server_key_never_reaches_the_browser(monkeypatch):
    monkeypatch.setenv("GOOGLE_MAPS_SERVER_KEY", "server-secret")
    body = client().get("/api/v1/config", headers=H).text
    assert "server-secret" not in body


# ---------------------------------------------------------------- routes
def test_route_without_a_key_is_a_curve_with_a_city_speed_eta():
    j = client().get("/api/v1/geo/route?from=13.0418,80.2341&to=13.0827,80.2707", headers=H).json()
    assert j["ok"] and j["src"] == "line" and len(j["path"]) >= 10
    assert j["path"][0] == pytest.approx([13.0418, 80.2341], abs=1e-5) and j["path"][-1] == pytest.approx([13.0827, 80.2707], abs=1e-5)
    assert 5 < j["km"] < 12 and j["min"] >= 2


def test_route_checks_its_input():
    c = client()
    assert c.get("/api/v1/geo/route?from=13.04&to=13.08,80.27", headers=H).status_code == 400
    assert c.get("/api/v1/geo/route?from=51.5,-0.12&to=13.08,80.27", headers=H).status_code == 400   # outside India


def test_decode_polyline_matches_googles_example():
    assert places.decode_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@") == [[38.5, -120.2], [40.7, -120.95], [43.252, -126.453]]


def test_route_uses_google_routes_with_the_server_key(monkeypatch):
    monkeypatch.setenv("GOOGLE_MAPS_SERVER_KEY", "k")
    seen = {}

    def fake(url, body, fields, timeout=12):
        seen.update(url=url, body=body, fields=fields)
        return {"routes": [{"duration": "754s", "distanceMeters": 6120, "polyline": {"encodedPolyline": "_p~iF~ps|U_ulLnnqC"}}]}

    monkeypatch.setattr(places, "_gpost", fake)
    j = client().get("/api/v1/geo/route?from=13.0418,80.2341&to=13.0827,80.2707", headers=H).json()
    assert j["src"] == "google" and j["km"] == 6.1 and j["min"] == 13 and j["path"] == [[38.5, -120.2], [40.7, -120.95]]
    assert "computeRoutes" in seen["url"] and seen["body"]["travelMode"] == "TWO_WHEELER" and "encodedPolyline" in seen["fields"]


def test_route_falls_back_when_the_routes_api_is_not_enabled_and_does_not_retry_for_an_hour(monkeypatch):
    monkeypatch.setenv("GOOGLE_MAPS_SERVER_KEY", "k")
    calls = []

    def refused(*a, **k):
        calls.append(1)
        raise urllib.error.HTTPError("https://routes.googleapis.com", 403, "Routes API has not been used in project", {}, None)

    monkeypatch.setattr(places, "_gpost", refused)
    c = client()
    j = c.get("/api/v1/geo/route?from=13.0418,80.2341&to=13.0827,80.2707", headers=H).json()
    assert j["src"] == "line" and len(calls) == 1
    j = c.get("/api/v1/geo/route?from=12.9716,80.2200&to=13.0067,80.2206", headers=H).json()   # another pair: still not retried
    assert j["src"] == "line" and len(calls) == 1
    assert places.routes_status()["google"] is False


def test_a_long_route_never_spends_a_routes_call(monkeypatch):
    monkeypatch.setenv("GOOGLE_MAPS_SERVER_KEY", "k")
    monkeypatch.setattr(places, "_gpost", lambda *a, **k: pytest.fail("no Routes call for 600 km"))
    j = client().get("/api/v1/geo/route?from=13.08,80.27&to=17.38,78.48", headers=H).json()
    assert j["src"] == "line"


# ---------------------------------------------------------------- the picker's address line
def test_picker_reverse_geocode_prefers_google_and_keeps_its_fields(monkeypatch):
    monkeypatch.setenv("GOOGLE_MAPS_SERVER_KEY", "k")
    geo = {"status": "OK", "results": [
        {"formatted_address": "Ramaniyam Ocean, 12, 4th Main Rd, Besant Nagar, Chennai, Tamil Nadu 600090, India",
         "address_components": [{"long_name": "Ramaniyam Ocean", "types": ["premise"]}, {"long_name": "4th Main Road", "types": ["route"]},
                                {"long_name": "Besant Nagar", "types": ["sublocality_level_1", "sublocality"]}, {"long_name": "Chennai", "types": ["locality"]},
                                {"long_name": "Tamil Nadu", "types": ["administrative_area_level_1"]}, {"long_name": "600090", "types": ["postal_code"]}]}]}
    monkeypatch.setattr(places, "_gget", lambda *a, **k: geo)
    monkeypatch.setattr(booking, "_nominatim", lambda *a, **k: pytest.fail("OSM must not be called when Google answers"))
    j = client().get("/api/v2/geo/reverse?lat=13.0003&lng=80.2667", headers=H).json()
    assert j["title"] == "Ramaniyam Ocean" and j["area"] == "Besant Nagar" and j["city"] == "Chennai" and j["pin"] == "600090"
    assert j["road"] == "4th Main Road" and "serve" in j


def test_picker_reverse_geocode_uses_openstreetmap_without_a_key(monkeypatch):
    monkeypatch.setattr(booking, "_nominatim", lambda path, params: {"name": "", "address": {"road": "Elliot's Beach Road", "suburb": "Besant Nagar", "city": "Chennai", "postcode": "600090", "state": "Tamil Nadu"}})
    j = client().get("/api/v2/geo/reverse?lat=13.0003&lng=80.2667", headers=H).json()
    assert j["area"] == "Besant Nagar" and j["pin"] == "600090" and j["title"] == "Elliot's Beach Road"


def test_nearby_blood_lists_partner_blood_banks_first(monkeypatch):
    monkeypatch.setattr(places, "_get", lambda *a, **k: {"elements": []})
    s = SessionLocal()
    sid = "bbmaps01"
    if not s.get(Store, sid):
        s.add(Store(id=sid, kind="bloodbank", name="Maps Test Blood Bank", city="Chennai", area="Adyar", lat=13.006, lng=80.257, verified=True, active=True))
        s.commit()
    s.close()
    j = client().get("/api/v1/places?kind=blood&lat=13.0&lng=80.25", headers=H).json()
    assert any(p["id"] == sid and p["partner"] for p in j["partners"])


# ---------------------------------------------------------------- CSP: what the Maps JavaScript API needs, nothing wider
def _directive(csp, name):
    m = re.search(r"(?:^|;\s*)" + name + r"\s+([^;]*)", csp)
    return m.group(1).split() if m else []


def test_csp_allows_the_maps_javascript_api_and_nothing_wider():
    csp = server.CSP
    script, img, connect, font, style = (_directive(csp, d) for d in ("script-src", "img-src", "connect-src", "font-src", "style-src"))
    assert "https://maps.googleapis.com" in script and "https://maps.gstatic.com" in script
    for host in ("https://maps.googleapis.com", "https://maps.gstatic.com", "https://*.googleapis.com", "https://*.gstatic.com"):
        assert host in img and host in connect
    assert "https://fonts.gstatic.com" in font and "https://fonts.googleapis.com" in style
    for d in (script, img, connect, font, style):
        assert "*" not in d and "https:" not in d and "http:" not in d
    assert not any(x.startswith("https://*.google") and not x.endswith((".googleapis.com", ".gstatic.com")) for x in script + connect)
    assert "https://tile.openstreetmap.org" in img        # the fallback map keeps working


def test_csp_header_is_sent_with_the_app():
    r = client().get("/app", headers=H)
    assert "https://maps.gstatic.com" in r.headers["content-security-policy"]


def test_sos_live_page_draws_with_the_map_module_under_its_own_csp(monkeypatch):
    assert "/umap.js" in sos.PAGE and "drawMap" in sos.PAGE and "output=embed" in sos.PAGE   # Google's embed stays as the fallback
    csp = sos.PAGE_CSP
    assert "https://maps.googleapis.com" in _directive(csp, "script-src") and "https://maps.gstatic.com" in _directive(csp, "connect-src")
    assert "*" not in _directive(csp, "script-src")


# ---------------------------------------------------------------- the module is served and used on every map screen
def test_umap_is_served_as_javascript():
    r = client().get("/umap.js?v=1", headers=H)
    assert r.status_code == 200 and "javascript" in r.headers["content-type"] and "window.UMap" in r.text


def test_umap_loads_google_once_lazily_with_importlibrary_and_falls_back_to_osm():
    js = read("web/umap.js")
    assert js.count("maps.googleapis.com/maps/api/js") == 1 and "loading=async" in js and "importLibrary" in js
    assert "tile.openstreetmap.org" in js and "gm_authFailure" in js and "/api/v1/config" in js
    assert "#2F5BFF" in js and "/api/v1/geo/route" in js
    assert "places" not in re.findall(r"libraries=([a-z,]+)", js)   # the browser key is for the Maps JavaScript API only
    for kind in ("home", "lab", "pharmacy", "hospital", "clinic", "blood", "tech", "rider", "sos"):
        assert re.search(r"\b" + kind + r"\s*:", js), kind


@pytest.mark.parametrize("rel", ["web/uh.html", "partner/index.html", "admin/index.html", "tech/index.html"])
def test_every_app_with_a_map_loads_the_module(rel):
    assert re.search(r'<script src="/umap\.js\?v=\d+" defer></script>', read(rel))


def test_geopick_uses_the_shared_module():
    js = read("web/geopick.js")
    assert "/umap.js" in js and "UMap" in js and "maps.googleapis.com" not in js
    for rel in ("web/uh.html", "partner/index.html", "admin/index.html"):
        assert "geopick.js?v=5" not in read(rel)


def test_family_app_maps_are_wired():
    uh = read("web/uh.html")
    assert "UMap.track(el" in uh and "async function openNearby(" in uh and "/api/v1/places?kind=" in uh
    assert "umList('#vzmap'" in uh and "umList('#lbmap'" in uh and "umList('#phmap'" in uh and "k:'sos'" in uh
    assert "google.com/maps/search/diagnostic+lab+near+me" not in uh and "google.com/maps/search/pharmacy+near+me" not in uh
    assert "async function pinMap(" not in uh and "const MAPSTYLE=" not in uh   # the old map code is gone


def test_partner_order_map_only_once_the_address_is_shown():
    p = read("partner/index.html")
    i = p.index("k:'ord-'+o.id")
    cond = p[p.rindex("${o.addr&&", 0, i):i]
    assert "!o.addrHidden" in cond and "o.addr.lat" in cond and cond.index("!o.addrHidden") < cond.index("bmap")


def test_partner_view_still_hides_the_door_before_the_visit_day(monkeypatch):
    from api.models import Order
    o = Order(id="o-maps", status="confirmed", slot="Mon 1 Jan · 7:00 AM", addr={"lat": 13.0, "lng": 80.2, "area": "Adyar", "pin": "600020", "line1": "12"})
    j = {"addr": dict(o.addr), "address": "12, Adyar"}
    monkeypatch.setattr(booking, "_visit_day", lambda o: False)   # a visit in the future
    booking.partner_view(o, j)
    assert j.get("addrHidden") and "lat" not in j["addr"]


def test_public_partner_pages_upgrade_their_map():
    from api import public_pages
    html = public_pages.tiles(13.0, 80.25, "lab", "A Lab")
    spec = json.loads(re.search(r'data-umap="([^"]+)"', html).group(1).replace("&quot;", '"'))
    assert spec["p"][0][:3] == [13.0, 80.25, "lab"] and "um-static" in html and "tile.openstreetmap.org" in html
    assert '<script src="/umap.js?v=1" defer></script>' in read("api/public_pages.py")
