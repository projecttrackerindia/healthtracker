"""Urban Health web server (FastAPI) for Railway.

* Serves the static web app from ./web with pre-compressed (br / gzip) variants, long-lived caching for
  fingerprinted assets and a strict set of security headers.
* Exposes /healthz for Railway's health check and a small versioned JSON API under /api/v1.

Run locally:   uvicorn server:app --reload
On Railway:    the Procfile / railway.json start command uses $PORT.
"""
from __future__ import annotations

import gzip
import json
import os
from contextlib import asynccontextmanager
from urllib.parse import urlencode
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response, RedirectResponse


from api.db import Base, engine, ensure_columns, ensure_indexes, session
from api import admin as admin_api, auth as auth_api, family as family_api, more as more_api, reminders, routes as public_api
from api.seed import seed_all

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
ADMIN = ROOT / "admin"
SITE = ROOT / "site"
# What is actually running. This read RAILWAY_GIT_COMMIT_SHA, which nothing on Cloud Run sets, so the health
# endpoint has reported "dev" since the move and has been no help at all in answering "did that deploy land?".
# deploy.sh now writes APP_VERSION into env.yaml from the commit it is building.
VERSION = (os.getenv("APP_VERSION") or os.getenv("RAILWAY_GIT_COMMIT_SHA") or "dev")[:12]
STARTED = time.time()

@asynccontextmanager
async def _lifespan(_app):
    _init_db()          # defined below; runs once when the server starts
    import threading
    threading.Thread(target=_indexnow_ping, daemon=True).start()   # tell Bing the pages changed
    yield


app = FastAPI(title="Urban Health", version=VERSION, lifespan=_lifespan, docs_url=None, redoc_url=None,
              # the API map is for development only; in production it is a free reconnaissance file
              openapi_url="/api/v1/openapi.json" if os.getenv("APP_ENV", "production") in ("development", "test") and os.getenv("OPENAPI", "") == "1" else None)
# Nothing compressed API responses before this: the phrase table, places and store lists all went out raw.
# GZipMiddleware skips anything that already carries Content-Encoding, so the pre-built .br variants below
# are untouched - this only catches what they miss, including /app for a client that does not accept brotli.
# Streamed answers (/ai/ask/stream) are left alone: gzip holds small writes back until it has a block to send, which
# would make an answer written word by word arrive all at once at the end (7 Dec 2026).
from fastapi.middleware.gzip import GZipMiddleware  # noqa: E402
app.add_middleware(GZipMiddleware, minimum_size=1024, exclude_content_types=("text/event-stream", "application/x-ndjson"))

# --------------------------------------------------------------------------------------------------
# Pre-compressed copies are only served when they match their source byte for byte. An index.html edited
# without re-running tools/compress.py would otherwise keep sending the OLD page to every browser.
# --------------------------------------------------------------------------------------------------
try:
    import brotli as _brotli  # type: ignore
except ImportError:  # without the module we cannot verify .br files, so we never serve them
    _brotli = None


def _verified_variants() -> set[Path]:
    ok: set[Path] = set()
    for base in (WEB, SITE):
        for alt in list(base.rglob("*.br")) + list(base.rglob("*.gz")):
            src = alt.with_suffix("")
            if not src.is_file():
                continue
            try:
                raw = alt.read_bytes()
                if alt.suffix == ".br":
                    if _brotli is None or _brotli.decompress(raw) != src.read_bytes():
                        continue
                elif gzip.decompress(raw) != src.read_bytes():
                    continue
            except Exception:
                continue
            ok.add(alt)
    return ok


VARIANTS = _verified_variants()
_skipped = [str(a.relative_to(ROOT)) for b in (WEB, SITE) for a in list(b.rglob("*.br")) + list(b.rglob("*.gz")) if a not in VARIANTS]
if _skipped:
    print(f"[Urban Health] WARNING: {len(_skipped)} stale compressed file(s) ignored; run tools/compress.py: {', '.join(_skipped[:5])}", flush=True)


def _variant(p: Path, request: Request) -> tuple[Path, str | None]:
    ae = request.headers.get("accept-encoding", "")
    for enc, suf in (("br", ".br"), ("gzip", ".gz")):
        alt = p.with_name(p.name + suf)
        if enc in ae and alt in VARIANTS:
            return alt, enc
    return p, None



def _migrate():
    try:
        Base.metadata.create_all(engine)
    except Exception as e:  # another worker made it a moment earlier
        if "already exists" not in str(e) and "duplicate" not in str(e).lower():
            raise
    ensure_columns()
    ensure_indexes()


def _init_db():
    # Several workers start together. On Postgres they take turns (an advisory lock), so a new table or column is
    # made once instead of every worker racing to make it and one of them failing the start.
    if engine.dialect.name == "postgresql":
        from sqlalchemy import text as _t
        with engine.connect() as c:
            c.execute(_t("SELECT pg_advisory_lock(7240311)"))
            try:
                _migrate()
            finally:
                c.execute(_t("SELECT pg_advisory_unlock(7240311)"))
                c.commit()
    else:
        _migrate()
    try:                     # post-quantum primitives must work before anyone's data is sealed with them
        from api import pqc as _pqc
        print("[pqc] self-test", _pqc.selftest(), "key", _pqc.current().kid, flush=True)
    except Exception as e:
        print("[pqc] SELF-TEST FAILED:", type(e).__name__, str(e)[:200], flush=True)
        raise
    with session() as db:
        seed_all(db)
        try:
            shop_api.ensure_shop(db)
        except Exception as e:
            print("[shop] seed failed:", str(e)[:160], flush=True)
    reminders.start()
    dispatch_api.start()
    proactive_api.start()
    from api import tasks as _tasks
    _tasks.standby_start()    # runs reminders itself if nothing else has for a few minutes
    from api import people as _people
    _people.start_purge()
    from api import onboard as _onboard
    _onboard.start_compliance()   # daily licence / registration expiry check
    try:
        with session() as db:
            print("[redate] reports re-dated:", _people.redate(db), flush=True)
    except Exception as e:
        print("[redate] skipped:", str(e)[:160], flush=True)


app.include_router(public_api.r)
from api import ops as _ops  # noqa: E402
from api import share2 as _share2  # noqa: E402
app.include_router(_ops.r)
app.include_router(_share2.r)
from api import food as _food  # noqa: E402
app.include_router(_food.r)
app.include_router(auth_api.r)
app.include_router(family_api.r)
app.include_router(more_api.r)
app.include_router(admin_api.r)
from api import onboard as _onboard  # noqa: E402
app.include_router(_onboard.ar)
app.include_router(_onboard.pr)
app.include_router(_onboard.pub)
from api import console as _console  # noqa: E402
app.include_router(_console.r)
from api import ops2 as _ops2  # noqa: E402
app.include_router(_ops2.ar)
app.include_router(_ops2.fr)
from api import partners2 as _p2  # noqa: E402
app.include_router(_p2.ar)
app.include_router(_p2.pr)
from api import catalog as _cat  # noqa: E402
app.include_router(_cat.ar)
app.include_router(_cat.pub)
from api import public_pages as _pub  # noqa: E402
app.include_router(_pub.r)
from api import seo as _seo  # noqa: E402   favicons, verification tags and the feature pages (12 Dec 2026)
app.include_router(_seo.r)
from api import phase5 as _p5  # noqa: E402
app.include_router(_p5.ar)
from api import desk as _desk  # noqa: E402
app.include_router(_desk.r)
from api import labdesk as _labdesk  # noqa: E402
app.include_router(_labdesk.r)
from api import clinicdesk as _clinicdesk  # noqa: E402
app.include_router(_clinicdesk.r)
from api import campus as _campus  # noqa: E402
app.include_router(_campus.r)
from api import askdesk as _askdesk  # noqa: E402
app.include_router(_askdesk.r)
from api import plandesk as _plandesk  # noqa: E402
app.include_router(_plandesk.r)
from api import carelink as _carelink  # noqa: E402
app.include_router(_carelink.r)
app.include_router(_carelink.pr)
from api import activity as _activity  # noqa: E402
app.include_router(_activity.r)
app.include_router(_p5.fr)
from api import places as places_api, billing as billing_api, inbox as inbox_api, partner as partner_api  # noqa: E402
app.include_router(places_api.r)
app.include_router(billing_api.r)
app.include_router(inbox_api.r)
app.include_router(partner_api.r)
from api import pops as pops_api  # noqa: E402   partner Today, earnings ledger, bulk report matching
app.include_router(pops_api.r)
from api import consult as consult_api  # noqa: E402
from api import eye as eye_api  # noqa: E402
app.include_router(consult_api.r)
app.include_router(consult_api.pr)
app.include_router(consult_api.ws)
app.include_router(eye_api.pr)
app.include_router(eye_api.fr)
from api import proactive as proactive_api  # noqa: E402
from api import tasks as tasks_api  # noqa: E402
from api import tech as tech_api  # noqa: E402
from api import business as business_api  # noqa: E402
from api import verify as verify_api  # noqa: E402
app.include_router(proactive_api.r)
app.include_router(tasks_api.r)
from api import keyrotate as keyrotate_api  # noqa: E402
app.include_router(keyrotate_api.r)          # owner-only: encryption key age and rotation readiness
app.include_router(tech_api.r)
app.include_router(business_api.r)
app.include_router(verify_api.r)
from api import abdm as abdm_api, export as export_api, medid as medid_api, network as network_api  # noqa: E402
app.include_router(medid_api.r)
from api import uplink as uplink_api  # noqa: E402
app.include_router(uplink_api.r)
app.include_router(uplink_api.pub)
from api import replink as replink_api  # noqa: E402
app.include_router(replink_api.r)
app.include_router(replink_api.lab)
app.include_router(replink_api.pub)
from api import compliance as compliance_api  # noqa: E402
app.include_router(compliance_api.ar)
app.include_router(compliance_api.pub)
app.include_router(export_api.r)
app.include_router(network_api.r)
app.include_router(network_api.ar)
app.include_router(abdm_api.r)
from api import upipay as upipay_api  # noqa: E402
app.include_router(upipay_api.r)
app.include_router(upipay_api.ar)
from api import rzp as rzp_api  # noqa: E402
app.include_router(rzp_api.r)
from api import digilocker as digilocker_api  # noqa: E402
app.include_router(digilocker_api.r)
from api import apps as apps_api, fitbit as fitbit_api, shop as shop_api, wearables as wear_api  # noqa: E402
app.include_router(apps_api.r)
app.include_router(fitbit_api.r)
app.include_router(wear_api.r)
from api import sos as sos_api  # noqa: E402
app.include_router(sos_api.r)
from api import summary as summary_api  # noqa: E402
app.include_router(summary_api.r)
from api import backup as backup_api  # noqa: E402
app.include_router(backup_api.r)
from api import i18n as i18n_api  # noqa: E402
app.include_router(i18n_api.r)
app.include_router(shop_api.r)
app.include_router(shop_api.ar)
from api import bagshop as bagshop_api  # noqa: E402  the hospital bag page's checkout
app.include_router(bagshop_api.r)
app.include_router(bagshop_api.ar)
app.include_router(bagshop_api.sr)
from api import bagreturns as bagreturns_api  # noqa: E402  returns, exchanges and refunds for hospital bag orders
app.include_router(bagreturns_api.r)
app.include_router(bagreturns_api.xr)
from api import anatomy_review as anatomy_api  # noqa: E402  research-team review of the anatomy models we built
app.include_router(anatomy_api.r)
app.include_router(anatomy_api.xr)
from api import blood as blood_api  # noqa: E402
app.include_router(blood_api.r)
app.include_router(blood_api.pr)
from api import queue as queue_api  # noqa: E402
app.include_router(queue_api.r)
app.include_router(queue_api.pr)
from api import hosdesk as hosdesk_api  # noqa: E402  Urban Health hospital desk: the shared front desk, staff PIN, all doctors at once
app.include_router(hosdesk_api.r)
from api import wear2 as wear2_api  # noqa: E402  watches and health devices for the signed-in app (/api/v2/wear)
app.include_router(wear2_api.r)
from api import aiswitch as aiswitch_api  # noqa: E402  AI off switches: platform, organisation, role, person
app.include_router(aiswitch_api.fr)
app.include_router(aiswitch_api.pr)
app.include_router(aiswitch_api.ar)
from api import opbook as opbook_api  # noqa: E402  OP slot booking: real slots, pay ahead, pass and kiosk, leave, no-shows
app.include_router(opbook_api.r)
app.include_router(opbook_api.pr)
app.include_router(opbook_api.kr)
from api import host as host_api  # noqa: E402  Host mode: shops and labs go online and orders ring them, Uber-style
app.include_router(host_api.r)
app.include_router(host_api.ra)
from api import famux as famux_api  # noqa: E402  family Home: guided first-time setup and urgent Today items
app.include_router(famux_api.r)
app.add_middleware(aiswitch_api.Middleware)


@app.get("/api/v1/pqc", include_in_schema=False)
def pqc_info():
    """Public: the algorithms and public keys behind signed reports, so anyone can check one."""
    from api import pqc
    return pqc.public_info()
from api import visit as visit_api  # noqa: E402
from api import bank as bank_api  # noqa: E402
app.include_router(bank_api.pr)
app.include_router(bank_api.fr)
app.include_router(visit_api.r)
app.include_router(visit_api.pr)
from api import people as people_api  # noqa: E402
app.include_router(people_api.r)
from api import surprise as surprise_api  # noqa: E402
app.include_router(surprise_api.r)
from api import booking as booking_api
app.include_router(booking_api.r)
from api import schemes as schemes_api
app.include_router(schemes_api.r)
from api import dispatch as dispatch_api
app.include_router(dispatch_api.r)
from api import mydoctors as mydoctors_api
app.include_router(mydoctors_api.r)
from api import saas as saas_api  # noqa: E402   partners subscribe; families are free (11 Dec 2026)
app.include_router(saas_api.partner_router())
app.include_router(saas_api.public_router())
app.include_router(saas_api.admin_router())

# --------------------------------------------------------------------------------------------------
# Security headers. The app uses inline scripts/styles and a blob: web worker, WebGL and (for SOS)
# geolocation, so the CSP allows exactly that and nothing from other origins.
# Google Maps JavaScript API (web/umap.js): scripts from maps.googleapis.com and maps.gstatic.com, tiles and pins as images
# from *.googleapis.com / *.gstatic.com, its own requests to the same hosts, Roboto from fonts.googleapis.com/gstatic.com.
# --------------------------------------------------------------------------------------------------
CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval' blob: https://accounts.google.com https://checkout.razorpay.com https://maps.googleapis.com https://maps.gstatic.com https://www.gstatic.com https://www.google.com https://www.recaptcha.net; "
    "worker-src 'self' blob:; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://accounts.google.com; "
    "img-src 'self' data: blob: https://i.ytimg.com https://tile.openstreetmap.org https://*.tile.openstreetmap.org https://maps.googleapis.com https://maps.gstatic.com https://*.googleapis.com https://*.gstatic.com; "
    "font-src 'self' data: https://fonts.gstatic.com; "
    "connect-src 'self' wss://urbanhealth.in wss://www.urbanhealth.in blob: data: https://accounts.google.com https://api.razorpay.com https://lumberjack.razorpay.com https://maps.googleapis.com https://maps.gstatic.com https://*.googleapis.com https://*.gstatic.com https://identitytoolkit.googleapis.com https://securetoken.googleapis.com https://www.googleapis.com; "
    "media-src 'self' blob:; "
    "frame-src 'self' https://accounts.google.com https://www.youtube-nocookie.com https://www.youtube.com https://api.razorpay.com https://checkout.razorpay.com https://www.google.com https://www.recaptcha.net https://*.firebaseapp.com; "
    "manifest-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)
SECURITY = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "geolocation=(self), camera=(self), microphone=(self), display-capture=(), payment=(self), publickey-credentials-create=(self), publickey-credentials-get=(self)",
    "Cross-Origin-Opener-Policy": "same-origin",
    # Two years and preload (13 Dec 2026): browsers on the preload list never try plain HTTP to urbanhealth.in, not
    # even on the very first visit, so nobody on the same Wi-Fi can strip TLS before HSTS has been seen.
    "Strict-Transport-Security": "max-age=63072000; includeSubDomains; preload",
}


# One address for the whole site. The sign-in cookie belongs to the exact host that set it, so someone who signs in on
# www.urbanhealth.in and opens urbanhealth.in/app (or the other way round) would look signed out.
CANONICAL = (os.getenv("CANONICAL_HOST") or "").strip().lower()  # e.g. urbanhealth.in; set it only after both addresses resolve


# Endpoints only the classic app called (legacy/classic-app.html, not served since 7 Dec 2026). The signed-in app uses
# /api/v2 for all of these, so in production they answer 410 Gone instead of reading or writing family data on the
# classic app's anonymous household key. Dev and test servers keep them until the tests that use them are retired;
# RETIRE_CLASSIC=0 or 1 overrides either way. Delete the routes themselves together with legacy/ and those tests.
import re as _re  # noqa: E402
RETIRED = [(m, _re.compile(p)) for m, p in (
    ("GET|PUT|DELETE", r"/api/v1/sync"), ("GET", r"/api/v1/family/invites"), ("POST", r"/api/v1/family/accounts/[^/]+/role"),
    ("DELETE", r"/api/v1/family/accounts/[^/]+"), ("POST", r"/api/v1/family/me"), ("GET|POST|DELETE", r"/api/v1/fitbit(/.*)?"),
    ("GET", r"/api/v1/wear/status"), ("POST", r"/api/v1/wear/[^/]+/(start|sync)"), ("DELETE", r"/api/v1/wear/[^/]+/[^/]+"),
    ("GET", r"/api/v1/files"), ("GET", r"/api/v1/messages/threads"), ("GET|POST", r"/api/v1/appointments"),
    ("POST", r"/api/v1/ai/insight"), ("GET", r"/api/v1/report/weekly"), ("POST", r"/api/v1/auth/two-step"), ("POST", r"/api/v1/auth/profile"))]


def retire_classic() -> bool:
    v = os.getenv("RETIRE_CLASSIC", "").strip()
    return v == "1" if v in ("0", "1") else os.getenv("APP_ENV", "production") == "production"


def retired(method: str, path: str) -> bool:
    return retire_classic() and any(method in m.split("|") and rx.fullmatch(path) for m, rx in RETIRED)


@app.middleware("http")
async def headers(request: Request, call_next):
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(":")[0].lower()
    if CANONICAL and host == "www." + CANONICAL and request.method in ("GET", "HEAD") and request.url.path != "/healthz":
        q = ("?" + request.url.query) if request.url.query else ""
        return Response(status_code=308, headers={"Location": f"https://{CANONICAL}{request.url.path}{q}"})
    # the website demo runs with a throw-away "demo-…" key: it may read, it may never order, book, pay, call or spend AI
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and request.url.path.startswith("/api/v1/") and (request.headers.get("x-dokko-key") or "").startswith("demo-"):
        if request.url.path not in ("/api/v1/hello", "/api/v1/beacon"):
            return JSONResponse({"detail": "This is the demo — sign in to do this for your own family."}, status_code=403)
    if retired(request.method, request.url.path.rstrip("/") or "/"):
        return JSONResponse({"detail": "This was part of the older Urban Health app, which has been retired. Please update the app."},
                            status_code=410, headers=SECURITY)
    try:
        resp: Response = await call_next(request)
    except Exception as exc:  # a crash is recorded and alerted once an hour; the person sees a calm message
        from api.ops import server_error
        server_error(request, exc)
        resp = JSONResponse({"detail": "Something went wrong on our side. Please try again."}, status_code=500)
    for k, v in SECURITY.items():
        resp.headers.setdefault(k, v)
    # the older twin of frame-ancestors, for browsers and scanners that only read this one
    resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN" if "frame-ancestors 'self'" in resp.headers.get("Content-Security-Policy", "") else "DENY")
    resp.headers.setdefault("Cross-Origin-Resource-Policy", "same-site")
    resp.headers.setdefault("X-Permitted-Cross-Domain-Policies", "none")
    if "server" in resp.headers:
        del resp.headers["server"]
    # Only the canonical address is allowed into a search index. The Cloud Run URL answers the same content, and if
    # Google indexes both, the two compete and the run.app one usually wins on crawl history — so it is told not to.
    if os.getenv("APP_ENV", "production") != "production" or (CANONICAL and host != CANONICAL):
        resp.headers["X-Robots-Tag"] = "noindex, nofollow"
    if request.url.path.startswith("/api/"):
        resp.headers.setdefault("Cache-Control", "no-store")
    return resp


# --------------------------------------------------------------------------------------------------
# API (Phase 1 starts here; every route is versioned)
# --------------------------------------------------------------------------------------------------
def _sw_version() -> str:
    """The service-worker cache name, which is what actually decides whether a family's phone picks up new
    front-end code. Read once at boot from the file we ship."""
    try:
        head = (ROOT / "web" / "sw.js").read_text(encoding="utf-8")[:120]
        import re as _re
        m = _re.search(r"const V='([^']+)'", head)
        return m.group(1) if m else ""
    except Exception:
        return ""


SW_VERSION = _sw_version()


@app.api_route("/healthz", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/api/health", methods=["GET", "HEAD"], include_in_schema=False)  # Cloud Run reserves /healthz at its front door
def healthz():
    return {"ok": True, "version": VERSION, "uptime_s": int(time.time() - STARTED),
            # Enough to answer "is the thing I just merged live?" from one public URL, without a shell.
            "built": os.getenv("APP_BUILT", ""), "sw": SW_VERSION}


_DEEP: dict = {"t": 0.0, "v": None}


@app.get("/api/health/deep", include_in_schema=False)
def health_deep():
    """For the daily check (9 Dec 2026): is the database answering, does the AI really reply, which SOS channels can the
    server drive, and is the disk filling? Cached 15 minutes so it can never be used to spend AI calls; no error text,
    no settings values, only yes/no and numbers."""
    if _DEEP["v"] and time.time() - _DEEP["t"] < 900:
        return _DEEP["v"]
    import shutil
    from sqlalchemy import text as _text
    from api.db import SessionLocal
    from api import ai as _ai, sos as _sos
    db_ok = False
    try:
        with SessionLocal() as s:
            db_ok = s.execute(_text("select 1")).scalar() == 1
    except Exception as e:
        print("[deep] db:", type(e).__name__, flush=True)
    t = _ai.test_connection() if _ai.available() else {"ok": False}
    ch = {}
    try:
        ch = _sos.channels()
    except Exception as e:
        print("[deep] channels:", type(e).__name__, flush=True)
    du = shutil.disk_usage("/")
    v = {"ok": bool(db_ok and t.get("ok")), "version": VERSION, "db": db_ok, "ai": bool(t.get("ok")), "ai_ms": t.get("ms"),
         **{k: bool(ch.get(k)) for k in ("email", "push", "sms", "whatsapp")},
         "disk_free_gb": round(du.free / 1e9, 1), "checked": int(time.time())}
    _DEEP.update(t=time.time(), v=v)
    return v


# --------------------------------------------------------------------------------------------------
# Static files with pre-compressed variants
# --------------------------------------------------------------------------------------------------
TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
    ".webmanifest": "application/manifest+json",
    ".apk": "application/vnd.android.package-archive",
    ".bin": "application/octet-stream",
    ".glb": "model/gltf-binary",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".txt": "text/plain; charset=utf-8",
    ".webp": "image/webp",    # with X-Content-Type-Options: nosniff, Safari shows a broken image for a wrong type
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".avif": "image/avif",
    ".mp4": "video/mp4", ".webm": "video/webm", ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".woff": "font/woff", ".ttf": "font/ttf", ".pdf": "application/pdf", ".apk": "application/vnd.android.package-archive",
}
COMPRESSIBLE = {".html", ".js", ".css", ".json", ".svg", ".webmanifest", ".txt"}
NO_CACHE = {"index.html", "uh.html", "body.html", "baby.html", "eye.html", "sw.js", "manifest.webmanifest"}


def _safe(rel: str) -> Path:
    p = (WEB / rel).resolve()
    if WEB not in p.parents and p != WEB:
        raise HTTPException(404)
    return p


# The technician app. Its own URL, its own name, icon and colour, so it installs on a phone as a separate
# app — while being the same codebase, the same auth and the same deploy as everything else.
@app.api_route("/counter", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/counter/", methods=["GET", "HEAD"], include_in_schema=False)
def counter_page(request: Request):
    """The waiting-room screen. No sign-in: the token lives in the URL, which is what lets a television be
    set up once and then left alone."""
    return FileResponse(ROOT / "counter" / "index.html", media_type="text/html; charset=utf-8",
                        headers={"Cache-Control": "no-cache", "X-Frame-Options": "DENY"})


@app.api_route("/kiosk", methods=["GET", "HEAD"], include_in_schema=False)
def kiosk_page():
    """The check-in tablet at the entrance: patients scan their pass and get a token. Same link token as the hall TV."""
    return FileResponse(ROOT / "counter" / "kiosk.html", media_type="text/html; charset=utf-8",
                        headers={"Cache-Control": "no-cache", "X-Frame-Options": "DENY"})


# Strict script policy for the staff portals (13 Dec 2026). Admin, partner, technician and front-desk pages carry
# the most patient data and now have no inline event handlers, so their CSP drops 'unsafe-inline' for scripts:
# only our own files, the named third parties, and the exact inline <script> blocks in that page (by SHA-256)
# can run. An injected <script> or onerror= attribute is refused by the browser. Hashes are recomputed when the
# file changes, so a release never ships a stale policy.
_STRICT: dict[str, tuple[float, str]] = {}


def strict_csp(page: Path) -> str:
    import base64
    import hashlib
    import re as _re
    mt = page.stat().st_mtime
    hit = _STRICT.get(str(page))
    if hit and hit[0] == mt:
        return hit[1]
    html = page.read_text(encoding="utf-8")
    hashes = []
    for attrs, body in _re.findall(r"<script(\s[^>]*)?>(.*?)</script>", html, _re.S):
        if "src=" in (attrs or "") or not body:
            continue
        hashes.append("'sha256-" + base64.b64encode(hashlib.sha256(body.encode("utf-8")).digest()).decode() + "'")
    policy = CSP.replace("script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval'", "script-src 'self' 'wasm-unsafe-eval' " + " ".join(hashes), 1)
    policy = policy.replace("frame-ancestors 'none'", "frame-ancestors 'none'; script-src-attr 'none'", 1)
    _STRICT[str(page)] = (mt, policy)
    return policy


def _portal(page: Path) -> FileResponse:
    return FileResponse(page, media_type="text/html; charset=utf-8",
                        headers={"Cache-Control": "no-cache", "X-Frame-Options": "DENY", "Content-Security-Policy": strict_csp(page)})


@app.api_route("/desk", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/desk/{rest:path}", methods=["GET", "HEAD"], include_in_schema=False)
def desk_page(rest: str = ""):
    """Urban Health hospital front desk: staff PIN sign-in on an approved PC, OP desk, doctor console, timings, AI and security."""
    return _portal(ROOT / "desk" / "index.html")


@app.api_route("/tech", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/tech/", methods=["GET", "HEAD"], include_in_schema=False)
def tech_page(request: Request):
    return _portal(ROOT / "tech" / "index.html")


@app.api_route("/tech/sw.js", methods=["GET", "HEAD"], include_in_schema=False)
def tech_sw():
    """Collect's service worker: the app opens with no signal (the day's route is kept by the page itself)."""
    return FileResponse(ROOT / "tech" / "sw.js", media_type="text/javascript; charset=utf-8",
                        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/tech"})


@app.api_route("/tech/manifest.webmanifest", methods=["GET", "HEAD"], include_in_schema=False)
def tech_manifest():
    return FileResponse(ROOT / "tech" / "manifest.webmanifest", media_type="application/manifest+json",
                        headers={"Cache-Control": "public, max-age=3600"})


@app.api_route("/partner/sw.js", methods=["GET", "HEAD"], include_in_schema=False)
def partner_sw():
    """The partner app's own service worker: rings a new host-mode order on the phone even with the screen off."""
    return FileResponse(ROOT / "partner" / "sw.js", media_type="text/javascript; charset=utf-8",
                        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/partner/"})


@app.api_route("/partner", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/partner/{rest:path}", methods=["GET", "HEAD"], include_in_schema=False)
def partner_page(rest: str = ""):
    return _portal(ROOT / "partner" / "index.html")


@app.api_route("/admin", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/admin/{rest:path}", methods=["GET", "HEAD"], include_in_schema=False)
def admin_page(rest: str = ""):
    return _portal(ADMIN / "index.html")


def _conditional(request: Request, r: FileResponse):
    """FileResponse sets an ETag, but starlette only honours If-None-Match inside StaticFiles, which this app
    does not mount. Without this, `no-cache` on the 400 KB app shell meant revalidate-and-resend on every open
    instead of a 304."""
    tag = r.headers.get("etag")
    inm = request.headers.get("if-none-match")
    if tag and inm and tag in [t.strip() for t in inm.split(",")]:
        keep = {k: v for k, v in r.headers.items() if k.lower() in ("etag", "cache-control", "vary", "content-encoding")}
        return Response(status_code=304, headers=keep)
    return r


def _send(p: Path, request: Request, cache: str, status_code: int = 200):
    ext = p.suffix.lower()
    headers = {"Vary": "Accept-Encoding", "Cache-Control": cache}
    path = p
    if ext in COMPRESSIBLE:
        path, enc = _variant(p, request)
        if enc:
            headers["Content-Encoding"] = enc
    # stat_result up front: without it starlette sets the ETag during __call__, i.e. after we would have
    # looked for it, and every conditional request falls through to a full resend.
    resp = FileResponse(path, media_type=TYPES.get(ext, "application/octet-stream"), headers=headers,
                        stat_result=os.stat(path), status_code=status_code)
    return resp if status_code != 200 else _conditional(request, resp)


# landing page (public) at "/", the app at "/app"
@app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
def home(request: Request):
    """The website (site/home). Sign-in, sign-up, reset and invite links keep the page below, which holds those screens.

    GOOGLE_SITE_VERIFICATION / BING_SITE_VERIFICATION add the webmaster-tools meta tags and ORG_SAME_AS the brand's
    profiles to the Organization data. With none of them set the file goes out as it is, with its Brotli copy."""
    extra, same = _seo.verification_meta(), _seo.same_as()
    if not extra and not same:
        return _send(SITE / "home" / "index.html", request, "no-cache")
    s = (SITE / "home" / "index.html").read_text(encoding="utf-8")
    if extra:
        s = s.replace("<head>", "<head>\n" + extra, 1)
    if same:
        s = s.replace('"logo":"https://urbanhealth.in/brand/png/user-icon-512.png",',
                      '"logo":"https://urbanhealth.in/brand/png/user-icon-512.png","sameAs":' + json.dumps(same) + ",", 1)
    return Response(s, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache", "Vary": "Accept-Encoding"})


@app.api_route("/favicon.ico", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/favicon.svg", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/favicon-48x48.png", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/favicon-96x96.png", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/favicon-192x192.png", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/apple-touch-icon.png", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/apple-touch-icon-precomposed.png", methods=["GET", "HEAD"], include_in_schema=False)
def favicon(request: Request):
    """The favicon set (tools/favicons.py) at the site root, where browsers, iOS and Google's favicon crawler look.
    Google shows it beside search results only from a real file like these; the old inline data: icon never counted.
    A month in the browser cache: the names never change, and a new logo can wait that long to reach a tab."""
    name = request.url.path.lstrip("/").replace("apple-touch-icon-precomposed.png", "apple-touch-icon.png")
    return _send(WEB / name, request, "public, max-age=2592000, stale-while-revalidate=86400")


@app.api_route("/hospital-bag", methods=["GET", "HEAD"], include_in_schema=False)
def hospital_bag(request: Request):
    """The hospital bag shop (site/home/bag.html), linked from the landing page header next to Pregnancy."""
    return _send(SITE / "home" / "bag.html", request, "no-cache")


@app.api_route("/hospital-bag/policies", methods=["GET", "HEAD"], include_in_schema=False)
def hospital_bag_policies(request: Request):
    """Returns, refunds, delivery and the rest of the shop's customer policy (site/home/policies.html). The seller and
    grievance details come from the same legal settings as the privacy policy and terms."""
    import html as _html
    s = (SITE / "home" / "policies.html").read_text(encoding="utf-8")
    vals = {**LEGAL, "SUPPORT_PHONE": os.getenv("SUPPORT_PHONE", "").strip(), "GSTIN": os.getenv("LEGAL_GSTIN", "").strip()}
    # the page labels the officer itself, so the placeholder "Grievance Officer, Urban Health" reads as "Urban Health"
    vals["GRIEVANCE_NAME"] = vals["GRIEVANCE_NAME"].removeprefix("Grievance Officer, ").strip() or "Urban Health"
    s = s.replace("{{PHONE_PART}}", f' or call <a href="tel:{_html.escape(vals["SUPPORT_PHONE"].replace(" ", ""))}">{_html.escape(vals["SUPPORT_PHONE"])}</a>' if vals["SUPPORT_PHONE"] else "")
    s = s.replace("{{GSTIN_PART}}", f" GSTIN {_html.escape(vals['GSTIN'])}." if vals["GSTIN"] else "")
    for k, v in vals.items():
        s = s.replace("{{" + k + "}}", _html.escape(v))
    return Response(s, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})


# The usual addresses for a shop's policies (payment providers and people both try these) land on the one page.
@app.api_route("/returns", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/refunds", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/refund-policy", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/return-policy", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/cancellation-policy", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/shipping-policy", methods=["GET", "HEAD"], include_in_schema=False)
def policy_aliases(request: Request):
    p = request.url.path.strip("/")
    anchor = {"cancellation-policy": "#cancellations", "shipping-policy": "#delivery"}.get(p, "#returns")
    return RedirectResponse("/hospital-bag/policies" + anchor, 301)


@app.api_route("/signin", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/signup", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/reset", methods=["GET", "HEAD"], include_in_schema=False)
def auth_links(request: Request):
    """Sign-in, sign-up and reset all live in the app's own sign-in now; old links and bookmarks land there."""
    q = dict(request.query_params)
    mode = request.url.path.strip("/")
    if mode != "signin":
        q["auth"] = mode
    return RedirectResponse("/app" + ("?" + urlencode(q) if q else ""), 302)


@app.api_route("/join/{token}", methods=["GET", "HEAD"], include_in_schema=False)
def join_link(request: Request, token: str = ""):
    """Family invitations from the classic app: a standalone sign-up page (site/index.html)."""
    return _send(SITE / "index.html", request, "no-cache")


# --------------------------------------------------------------------------------------------------
# Search engines
# --------------------------------------------------------------------------------------------------
# Three pages are public and worth indexing: the landing page, the privacy policy and the terms. Everything else is
# either a signed-in surface or the same landing HTML under another path (/signin, /signup, /reset, /join/<token>),
# which is duplicate content — those carry a canonical back to "/" as well, but keeping crawlers out is cheaper than
# relying on it. The sitemap is generated rather than written by hand so a new public page cannot be forgotten here.
PUBLIC_PAGES = ("/", "/hospital-bag", "/hospital-bag/policies", "/privacy", "/terms", "/delete-account", *_seo.PAGES)
# lastmod for each page: the day its words last changed, written here by hand with the change. Not the file's mtime -
# inside the image every file carries the build day, so each deploy would claim every page changed and Google would
# learn to ignore the field. Pages missing here simply go without one.
PAGE_UPDATED = {"/": "2026-12-12", "/hospital-bag": "2026-12-12", "/hospital-bag/policies": "2026-12-11", "/privacy": "2026-12-11",
                "/terms": "2026-12-11", "/delete-account": "2026-12-11", **{p: _seo.page_updated(p) for p in _seo.PAGES}}
CRAWL_BLOCKED = ("/app", "/partner", "/admin", "/counter", "/kiosk", "/desk", "/tech", "/api/", "/signin", "/signup",
                 "/reset", "/join/", "/d/", "/s/", "/dr/", "/healthz")
# "/app" is a prefix rule, so it also covers /apple-touch-icon.png - the icon Google may pick for results. The longer
# Allow wins (Google and Bing both take the most specific rule).
CRAWL_ALLOWED = ("/s/home/", "/s/img/", "/s/fonts/", "/apple-touch-icon.png", "/apple-touch-icon-precomposed.png")


def _origin(request: Request) -> str:
    """The address to publish in robots.txt and the sitemap — the canonical one once it is configured."""
    if CANONICAL:
        return f"https://{CANONICAL}"
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(":")[0]
    scheme = request.headers.get("x-forwarded-proto") or request.url.scheme
    return f"{scheme}://{host}" if host else str(request.base_url).rstrip("/")


@app.api_route("/robots.txt", methods=["GET", "HEAD"], include_in_schema=False)
def robots(request: Request):
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(":")[0].lower()
    # Anything that is not the canonical address — the Cloud Run URL, a preview revision — is closed to crawlers
    # entirely, so there is only ever one copy of this site in an index.
    if (CANONICAL and host != CANONICAL) or os.getenv("APP_ENV", "production") != "production":
        body = "User-agent: *\nDisallow: /\n"
    else:
        lines = ["User-agent: *"]
        lines += [f"Disallow: {p}" for p in CRAWL_BLOCKED]
        # The public pages load their scripts, 3D models, images and fonts from these folders under /s/. Google takes
        # the longest matching rule, so these win over "Disallow: /s/" and it can render the pages as visitors see them.
        lines += [f"Allow: {p}" for p in CRAWL_ALLOWED]
        lines += ["", f"Sitemap: {_origin(request)}/sitemap.xml", ""]
        body = "\n".join(lines)
    return Response(body, media_type="text/plain; charset=utf-8", headers={"Cache-Control": "public, max-age=3600"})


# Android apps (android/). assetlinks.json proves urbanhealth.in and the apps share an owner, so Android opens them
# full-screen with no browser bar. The fingerprint is the release signing key's; a Play Store listing adds its own.
ANDROID_PACKAGES = ("in.urbanhealth.app", "in.urbanhealth.partner")
ANDROID_CERTS = [c.strip() for c in os.getenv("ANDROID_CERT_SHA256", "98:CB:93:0A:95:BE:59:E0:E0:F7:69:F6:95:D0:35:0A:"
                 "0E:1C:72:FE:4A:58:CE:D3:9F:62:9E:F2:E7:3C:E3:B0").split(",") if c.strip()]
DOWNLOADS = {"urbanhealth.apk": "Urban-Health.apk", "urbanhealth-partner.apk": "Urban-Health-Partner.apk"}


@app.api_route("/.well-known/assetlinks.json", methods=["GET", "HEAD"], include_in_schema=False)
def assetlinks():
    body = [{"relation": ["delegate_permission/common.handle_all_urls"],
             "target": {"namespace": "android_app", "package_name": pkg, "sha256_cert_fingerprints": ANDROID_CERTS}}
            for pkg in ANDROID_PACKAGES]
    return JSONResponse(body, headers={"Cache-Control": "public, max-age=3600", "Access-Control-Allow-Origin": "*"})


@app.api_route("/download/{name}", methods=["GET", "HEAD"], include_in_schema=False)
def download(name: str):
    if name not in DOWNLOADS:
        raise HTTPException(404)
    return FileResponse(SITE / "downloads" / name, media_type="application/vnd.android.package-archive",
                        filename=DOWNLOADS[name], headers={"Cache-Control": "no-cache"})


@app.api_route("/.well-known/security.txt", methods=["GET", "HEAD"], include_in_schema=False)
def security_txt(request: Request):
    """RFC 9116. It tells somebody who finds a hole in a health app where to send it instead of selling it.

    Served only when there is a real address behind it: a security.txt naming a mailbox nobody reads is worse than
    none, because a finder who gets a bounce usually stops trying. Expires is required by the spec, and a date in
    the past makes the file invalid, so it is always a year out from the request."""
    contact = (os.getenv("SECURITY_EMAIL") or os.getenv("SUPPORT_EMAIL") or "").strip()
    if not contact:
        raise HTTPException(404)
    expires = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=365)
    body = (f"Contact: mailto:{contact}\n"
            f"Expires: {expires.isoformat().replace('+00:00', 'Z')}\n"
            f"Preferred-Languages: en, hi\n"
            f"Canonical: {_origin(request)}/.well-known/security.txt\n")
    return Response(body, media_type="text/plain; charset=utf-8",
                    headers={"Cache-Control": "public, max-age=86400"})


def _partner_entries(origin: str) -> str:
    """Live partners and their city/area pages. Paused or unverified partners drop out on the next fetch."""
    import xml.sax.saxutils as _x
    from api.db import SessionLocal
    try:
        with SessionLocal() as db:
            paths = _pub.sitemap_paths(db)
    except Exception as e:
        print("[sitemap] partner pages skipped:", type(e).__name__, flush=True)
        return ""
    return "".join(f"<url><loc>{_x.escape(origin + p)}</loc><priority>{'0.6' if p.count('/') <= 3 else '0.7'}</priority></url>" for p in paths)


@app.api_route("/sitemap.xml", methods=["GET", "HEAD"], include_in_schema=False)
def sitemap(request: Request):
    import xml.sax.saxutils as _x
    origin = _origin(request)
    # lastmod comes from PAGE_UPDATED (hand-kept), never from file times: see there.
    def entry(path: str) -> str:
        mod = f"<lastmod>{PAGE_UPDATED[path]}</lastmod>" if path in PAGE_UPDATED else ""
        pri = "1.0" if path == "/" else ("0.8" if path == "/hospital-bag" or path in _seo.PAGES else "0.3")
        return f"<url><loc>{_x.escape(origin + path)}</loc>{mod}<priority>{pri}</priority></url>"
    xml = ('<?xml version="1.0" encoding="UTF-8"?>'
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
           + "".join(entry(p) for p in PUBLIC_PAGES) + _partner_entries(origin) + "</urlset>")
    return Response(xml, media_type="application/xml; charset=utf-8",
                    headers={"Cache-Control": "public, max-age=3600"})


# IndexNow (Bing, Yandex, Seznam, Naver): the key is public by design — search engines fetch it
# from /<key>.txt to prove the site owns the pings. Each new version tells them the public pages changed.
INDEXNOW_KEY = os.getenv("INDEXNOW_KEY", "5f3c9a1e7b2d48c6a0e4f19b83d7c2a6")


@app.api_route(f"/{INDEXNOW_KEY}.txt", methods=["GET", "HEAD"], include_in_schema=False)
def indexnow_key():
    return Response(INDEXNOW_KEY, media_type="text/plain; charset=utf-8")


def _indexnow_ping():
    """Best effort, once per start in production on the real address; never blocks or breaks startup."""
    if not CANONICAL or os.getenv("APP_ENV", "production") != "production" or os.getenv("INDEXNOW", "1") == "0" \
            or "PYTEST_CURRENT_TEST" in os.environ:   # tests never ping the real search engines
        return
    import json as _j, urllib.request as _u
    body = _j.dumps({"host": CANONICAL, "key": INDEXNOW_KEY,
                     "keyLocation": f"https://{CANONICAL}/{INDEXNOW_KEY}.txt",
                     "urlList": [f"https://{CANONICAL}{p}" for p in PUBLIC_PAGES]}).encode()
    try:
        req = _u.Request("https://api.indexnow.org/indexnow", data=body, method="POST",
                         headers={"Content-Type": "application/json; charset=utf-8"})
        with _u.urlopen(req, timeout=10) as r:
            print("[indexnow] pinged", len(PUBLIC_PAGES), "pages:", r.status, flush=True)
    except Exception as e:
        print("[indexnow] skipped:", type(e).__name__, flush=True)


# privacy policy and terms: legal details come from Railway variables so they can change without a code change
LEGAL = {
    "ENTITY": os.getenv("LEGAL_ENTITY", "Urban Health"),
    "ADDRESS": os.getenv("LEGAL_ADDRESS", "Chennai, Tamil Nadu, India"),
    "GRIEVANCE_NAME": os.getenv("GRIEVANCE_NAME", "Grievance Officer, Urban Health"),
    # the company's public address is support@urbanhealth.in; the admin sign-in address is never shown to the public
    "GRIEVANCE_EMAIL": os.getenv("GRIEVANCE_EMAIL") or os.getenv("SUPPORT_EMAIL") or "support@urbanhealth.in",
    "SUPPORT_EMAIL": os.getenv("SUPPORT_EMAIL") or "support@urbanhealth.in",
    "UPDATED": os.getenv("POLICY_UPDATED", "11 December 2026"),   # terms: free for families, partner plans (11 Dec 2026)
}


# The review address used before launch now points at the website itself.
@app.api_route("/preview", methods=["GET", "HEAD"], include_in_schema=False)
def site_preview(request: Request):
    from fastapi.responses import RedirectResponse
    return RedirectResponse("/", status_code=301)


@app.api_route("/privacy", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/terms", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/delete-account", methods=["GET", "HEAD"], include_in_schema=False)
def legal_page(request: Request):
    import html as _html
    s = (SITE / (request.url.path.strip("/") + ".html")).read_text(encoding="utf-8")
    for k, v in LEGAL.items():
        s = s.replace("{{" + k + "}}", _html.escape(v))
    return Response(s, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})


@app.api_route("/dr/{token}", methods=["GET", "HEAD"], include_in_schema=False)
def doctor_share(token: str):
    """A person's health summary shared with a doctor; the link ends by itself."""
    from api.db import session as _session
    with _session() as db:
        return _share2.public(token, db)


@app.api_route("/d/{token}", methods=["GET", "HEAD"], include_in_schema=False)
def shared_doc(token: str, request: Request, raw: str = ""):
    """A document shared with a doctor by link: a small viewer page, or the file itself with ?raw=1."""
    import html as _html

    from api.db import session as _session
    from api.more import shared_file

    with _session() as db:
        s, got = shared_file(token, db)
        if not s:
            return Response("<!doctype html><meta charset=utf-8><title>Link expired</title><body style='font-family:system-ui;padding:40px;max-width:520px;margin:auto'><h2>This link has expired</h2><p>The person who shared it can send a new one from Urban Health.</p>", status_code=404, media_type="text/html; charset=utf-8")
        row, data = got
        if raw == "1":
            s.views += 1
            return Response(data, media_type=row.mime, headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex", "Content-Disposition": f"inline; filename=\"{(row.name or 'document').replace(chr(34), '')}\""})
        label = _html.escape(s.label or row.name or "Document")
        exp = time.strftime("%d %b %Y, %H:%M", time.localtime(s.expires))
        body = f"<iframe src='/d/{token}?raw=1' title='{label}' style='width:100%;height:80vh;border:0;border-radius:12px;background:#fff'></iframe>" if row.mime == "application/pdf" else f"<img src='/d/{token}?raw=1' alt='{label}' style='max-width:100%;border-radius:12px'>"
        return Response(f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><meta name=robots content=noindex><title>{label} · shared via Urban Health</title>"
                        f"<body style='font-family:Inter,system-ui,sans-serif;background:#f4f5f8;margin:0;padding:20px'><div style='max-width:900px;margin:auto'><p style='color:#646b7e;font-size:13px;margin:0 0 8px'>Shared via Urban Health · link valid until {exp}</p><h2 style='margin:0 0 14px'>{label}</h2>{body}"
                        f"<p style='color:#646b7e;font-size:12px'>This document was shared by its owner for medical care. Please do not forward it.</p></div>", media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-store"})


@app.api_route("/app", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/app/", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/app/{rest:path}", methods=["GET", "HEAD"], include_in_schema=False)
def app_shell(request: Request, rest: str = ""):
    """The app (per-person records, /api/v2). Deep links (/app/records, /app/join/<token>) share one shell."""
    resp = _send(WEB / "uh.html", request, "no-cache")
    # Strict script policy, enforced (13 Dec 2026): the app's buttons are data-on… attributes run by web/uhrun.js, so
    # the page no longer allows inline script. Each inline <script> block is allowed by its hash; an injected <script>
    # or onerror=… does not run. Violations are reported (directive and line only) so a missed handler shows up.
    resp.headers["Content-Security-Policy"] = strict_csp(WEB / "uh.html") + "; report-uri /api/v1/csp-report"
    # "Continue with Google" opens Google's sign-in in a popup that hands the result back to this page. With COOP
    # same-origin the browser cuts that popup off and it shows blank, so this page uses Google's documented value:
    # popups the page opens keep their link to it; nothing that opens this page gets a handle on it (13 Dec 2026).
    resp.headers["Cross-Origin-Opener-Policy"] = "same-origin-allow-popups"
    return resp


@app.post("/api/v1/csp-report", include_in_schema=False)
async def csp_report(request: Request):
    """Browser CSP violation reports. Kept as counts by directive and source line only: never the page address
    (it can carry a record id), never the sample text, never anything about who sent it."""
    from api.auth import limit
    try:
        limit(request, "csp-report", 60, 60)
        body = await request.body()
        if len(body) > 8192:
            return Response(status_code=204)
        import json as _json
        r = (_json.loads(body or b"{}") or {}).get("csp-report") or {}
        d = str(r.get("effective-directive") or r.get("violated-directive") or "")[:40]
        src = str(r.get("source-file") or "").split("?")[0].split("#")[0][-60:]
        blocked = str(r.get("blocked-uri") or "")[:12]
        line = int(r.get("line-number") or 0)
        print(f"[csp] would block: {d} {blocked} at {src}:{line}", flush=True)
    except Exception:
        pass
    return Response(status_code=204)


@app.api_route("/baby", methods=["GET", "HEAD"], include_in_schema=False)
def baby_page(request: Request):
    """The pregnancy view: the real baby models by week inside the mother. Framed only by the app itself."""
    resp = _send(WEB / "baby.html", request, "no-cache")
    resp.headers["Content-Security-Policy"] = CSP.replace("frame-ancestors 'none'", "frame-ancestors 'self'")
    return resp


@app.api_route("/kid", methods=["GET", "HEAD"], include_in_schema=False)
def kid_page(request: Request):
    """Kids mode: the child's own organ screen (heart, lungs, tummy). Framed only by the app itself."""
    resp = _send(WEB / "kid.html", request, "no-cache")
    resp.headers["Content-Security-Policy"] = CSP.replace("frame-ancestors 'none'", "frame-ancestors 'self'")
    return resp


@app.api_route("/eye", methods=["GET", "HEAD"], include_in_schema=False)
def eye_page(request: Request):
    """The 3D eye: the patient's Eyes page (framed by the app) and the doctor's Explain view (framed by the partner portal).
    It receives the exams by postMessage and never calls the API itself."""
    resp = _send(WEB / "eye.html", request, "no-cache")
    resp.headers["Content-Security-Policy"] = CSP.replace("frame-ancestors 'none'", "frame-ancestors 'self'")
    return resp


@app.api_route("/body", methods=["GET", "HEAD"], include_in_schema=False)
def body_page(request: Request):
    """The full-screen 3D body. The app opens it in a frame and hands it the person's data by postMessage."""
    resp = _send(WEB / "body.html", request, "no-cache")
    resp.headers["Content-Security-Policy"] = CSP.replace("frame-ancestors 'none'", "frame-ancestors 'self'")
    return resp


@app.api_route("/tour", methods=["GET", "HEAD"], include_in_schema=False)
def tour_page():
    """The public 3D tour (marketing site) lives at /tour/; the slash keeps its relative links and #sections on one page."""
    return RedirectResponse("/tour/", status_code=308)


@app.api_route("/classic", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/classic/{rest:path}", methods=["GET", "HEAD"], include_in_schema=False)
def classic_shell(request: Request, rest: str = ""):
    """The previous app is gone (7 Dec 2026): the live app started fresh and the video visit moved into it. Old bookmarks
    land in the app; the browser keeps any #call=<id> on the way."""
    return RedirectResponse("/app", status_code=308)


HASHED = __import__("re").compile(r"\.[0-9a-f]{8}\.(glb|m4a|png|jpg|webp|js|css|woff2)$")


@app.api_route("/s/{rest:path}", methods=["GET", "HEAD"], include_in_schema=False)
def site_assets(rest: str, request: Request):
    p = (SITE / rest).resolve()
    if SITE not in p.parents or not p.is_file():
        raise HTTPException(404)
    # A name with a content hash (heart.22379efa.glb) never changes: a new version gets a new name. Browsers may keep
    # those for a year; everything else is checked again after a day.
    if HASHED.search(p.name):
        return _send(p, request, "public, max-age=31536000, immutable")
    return _send(p, request, "public, max-age=86400")


@app.api_route("/{full_path:path}", methods=["GET", "HEAD"], include_in_schema=False)
def static(full_path: str, request: Request):
    if full_path.startswith("api/"):
        raise HTTPException(404)
    rel = full_path or "index.html"
    p = _safe(rel)
    if p.is_dir():
        p = p / "index.html"
    if not p.is_file():  # single-page app: unknown paths fall back to the shell
        if "." in Path(rel).name:
            raise HTTPException(404)
        return _send(SITE / "404.html", request, "no-cache", status_code=404)
    ext = p.suffix.lower()
    headers = {"Vary": "Accept-Encoding"}
    name = p.name
    if name in NO_CACHE:
        headers["Cache-Control"] = "no-cache"
    elif rel.startswith("a/"):  # fingerprinted assets (models, fonts): cache for a year
        headers["Cache-Control"] = "public, max-age=31536000, immutable"
    else:
        headers["Cache-Control"] = "public, max-age=3600"
    path = p
    if ext in COMPRESSIBLE:
        path, enc = _variant(p, request)
        if enc:
            headers["Content-Encoding"] = enc
    # stat_result up front: without it starlette sets the ETag during __call__, i.e. after we would have
    # looked for it, and every conditional request falls through to a full resend.
    return _conditional(request, FileResponse(path, media_type=TYPES.get(ext, "application/octet-stream"),
                                              headers=headers, stat_result=os.stat(path)))
