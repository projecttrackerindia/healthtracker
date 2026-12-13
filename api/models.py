"""Tables. JSON columns hold small lists/dicts (items, timelines, features) so the schema stays short."""
from __future__ import annotations

import time
import uuid

from sqlalchemy import JSON, Boolean, Float, ForeignKey, Index, Integer, LargeBinary, String, Text

from .fieldcrypt import EncJSON, EncText
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def now() -> int:
    return int(time.time())


def new_id(prefix: str = "") -> str:
    return prefix + uuid.uuid4().hex[:12]


class Household(Base):
    """One Urban Health install (a family on a device). Identified by an anonymous key the app generates; no account yet."""

    __tablename__ = "households"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("h"))
    key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(80), default="")
    phone: Mapped[str] = mapped_column(String(24), default="")
    email: Mapped[str] = mapped_column(String(120), default="")
    city: Mapped[str] = mapped_column(String(80), default="")
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    plan: Mapped[str] = mapped_column(String(24), default="free")
    plan_until: Mapped[int | None] = mapped_column(Integer, nullable=True)
    members: Mapped[int] = mapped_column(Integer, default=1)
    blocked: Mapped[bool] = mapped_column(Boolean, default=False)
    notes: Mapped[str] = mapped_column(Text, default="")
    backup_at: Mapped[int | None] = mapped_column(Integer, nullable=True)      # last emailed copy of the record
    backup_to: Mapped[str] = mapped_column(String(200), default="")
    created: Mapped[int] = mapped_column(Integer, default=now)
    last_seen: Mapped[int] = mapped_column(Integer, default=now)
    orders: Mapped[list["Order"]] = relationship(back_populates="household")


class Store(Base):
    """A partner: pharmacy, diagnostic lab or hospital. Onboarded and verified in the admin panel."""

    __tablename__ = "stores"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("s"))
    kind: Mapped[str] = mapped_column(String(16), index=True)  # pharmacy | lab | hospital
    name: Mapped[str] = mapped_column(String(120))
    brand: Mapped[str] = mapped_column(String(80), default="")
    address: Mapped[str] = mapped_column(String(240), default="")
    area: Mapped[str] = mapped_column(String(80), default="")
    city: Mapped[str] = mapped_column(String(80), index=True)
    pin: Mapped[str] = mapped_column(String(12), default="")
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    phone: Mapped[str] = mapped_column(String(24), default="")
    hours: Mapped[str] = mapped_column(String(80), default="8 am – 10 pm")
    open_24h: Mapped[bool] = mapped_column(Boolean, default=False)
    licence: Mapped[str] = mapped_column(String(64), default="")  # drug licence / NABL number (admin-entered)
    gstin: Mapped[str] = mapped_column(String(20), default="")    # printed on receipts when present
    gst_pct: Mapped[int] = mapped_column(Integer, default=0)      # GST included in this seller's prices (0 = not shown separately)
    rating: Mapped[float] = mapped_column(Float, default=0)      # average of real ratings; 0 until the first one
    rating_n: Mapped[int] = mapped_column(Integer, default=0)
    discount_pct: Mapped[float] = mapped_column(Float, default=0)  # off MRP on medicines
    delivery: Mapped[bool] = mapped_column(Boolean, default=True)
    delivery_fee: Mapped[int] = mapped_column(Integer, default=30)
    free_above: Mapped[int] = mapped_column(Integer, default=499)
    eta_min: Mapped[int] = mapped_column(Integer, default=60)  # typical delivery / report time in minutes
    home_collection: Mapped[bool] = mapped_column(Boolean, default=False)  # labs
    collection_fee: Mapped[int] = mapped_column(Integer, default=0)
    # What we keep on this partner's orders. NULL means "whatever the platform default is"; a launch partner on
    # 0% is a real contract, so 0 and "unset" cannot be the same value.
    commission_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    # The screen in the waiting room signs in once, with a token in its URL, and then nobody touches it
    # again. A television that needs an email and a password every morning is a television that gets
    # switched off in week two.
    board_token: Mapped[str] = mapped_column(String(32), default="")
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    owner_email: Mapped[str] = mapped_column(EncText("stores.owner_email"), default="")      # encrypted; owner_ix
    owner_ix: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    created: Mapped[int] = mapped_column(Integer, default=now)
    # Onboarding: what families see before they walk in, and what we checked before letting them.
    landmark: Mapped[str] = mapped_column(String(160), default="")
    profile: Mapped[dict | None] = mapped_column(JSON, nullable=True)   # hours, access, languages, people, documents, PINs…
    photos: Mapped[list | None] = mapped_column(JSON, nullable=True)    # [{id,label,t,lat,lng,by}] — bytes encrypted in files
    pin_at: Mapped[int] = mapped_column(Integer, default=0)             # when the live pin was dropped at the shop
    pin_by: Mapped[str] = mapped_column(String(80), default="")
    pin_acc: Mapped[int] = mapped_column(Integer, default=0)            # metres, as the phone reported it
    step: Mapped[int] = mapped_column(Integer, default=1)               # onboarding step 1..6; 7 = live
    # Host mode (api/host.py): whether the shop or lab is taking orders right now, Uber-style. Settings and the
    # pause live in `host`; `seen_at` is the last heartbeat from an open partner screen.
    host: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    seen_at: Mapped[int] = mapped_column(Integer, default=0)
    items: Mapped[list["StoreItem"]] = relationship(back_populates="store", cascade="all, delete-orphan")
    tests: Mapped[list["LabTest"]] = relationship(back_populates="store", cascade="all, delete-orphan")


Index("ix_stores_geo", Store.kind, Store.lat, Store.lng)


class StoreItem(Base):
    """A medicine a pharmacy stocks, with its own price (MRP minus the store discount, or a specific price)."""

    __tablename__ = "store_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"), index=True)
    sku: Mapped[str] = mapped_column(String(40), index=True)  # catalogue id (para500 …)
    name: Mapped[str] = mapped_column(String(120))
    mrp: Mapped[int] = mapped_column(Integer)
    price: Mapped[int] = mapped_column(Integer)
    stock: Mapped[int] = mapped_column(Integer, default=20)
    store: Mapped[Store] = relationship(back_populates="items")


class LabTest(Base):
    __tablename__ = "lab_tests"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"), index=True)
    code: Mapped[str] = mapped_column(String(40), index=True)  # hb, hba1c, lipid …
    name: Mapped[str] = mapped_column(String(120))
    price: Mapped[int] = mapped_column(Integer)
    tat_hours: Mapped[int] = mapped_column(Integer, default=24)
    fasting: Mapped[bool] = mapped_column(Boolean, default=False)
    store: Mapped[Store] = relationship(back_populates="tests")


class Order(Base):
    """A medicine order or a lab booking. Status moves through a timeline the store (or the demo clock) advances."""

    __tablename__ = "orders"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("o").upper()[:10])
    household_id: Mapped[str] = mapped_column(ForeignKey("households.id"), index=True)
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16), default="medicine")  # medicine | lab
    items: Mapped[list] = mapped_column(EncJSON("orders.items"), default=list)  # [{sku,name,qty,price,rx}] or [{code,name,price}]
    subtotal: Mapped[int] = mapped_column(Integer, default=0)
    fee: Mapped[int] = mapped_column(Integer, default=0)
    discount: Mapped[int] = mapped_column(Integer, default=0)
    total: Mapped[int] = mapped_column(Integer, default=0)
    address: Mapped[str] = mapped_column(EncText("orders.address"), default="")
    member: Mapped[str] = mapped_column(EncText("orders.member"), default="")  # first name only, as the family typed it
    rx_shared: Mapped[bool] = mapped_column(Boolean, default=False)
    member_id: Mapped[str | None] = mapped_column(String(32), nullable=True)   # which family profile the order is for
    rx_files: Mapped[list | None] = mapped_column(JSON, nullable=True)         # prescription file ids the family chose to share
    addr: Mapped[dict | None] = mapped_column(EncJSON("orders.addr"), nullable=True)             # structured delivery / collection address {label,name,phone,line1,line2,landmark,area,city,state,pin,lat,lng}
    slot: Mapped[str] = mapped_column(String(40), default="")  # lab home-collection slot
    agent_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)   # the technician or rider doing this job
    accepted_at: Mapped[int | None] = mapped_column(Integer, nullable=True)               # when the facility took it
    started_at: Mapped[int | None] = mapped_column(Integer, nullable=True)                # when the agent set off
    arrived_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    done_at: Mapped[int | None] = mapped_column(Integer, nullable=True)                   # sample collected / parcel handed over
    status: Mapped[str] = mapped_column(String(24), default="placed", index=True)
    timeline: Mapped[list] = mapped_column(JSON, default=list)  # [{s,t}]
    eta: Mapped[int | None] = mapped_column(Integer, nullable=True)
    payment: Mapped[str] = mapped_column(String(24), default="cod")
    rating: Mapped[int | None] = mapped_column(Integer, nullable=True)          # the store: the report, the price, the service
    rating_tags: Mapped[list] = mapped_column(JSON, default=list)
    rating_note: Mapped[str] = mapped_column(EncText("orders.rating_note"), default="")
    # The visit is a separate judgement from the store. A family has a clear opinion about the person who stood
    # at their door with a needle, and it is not the same opinion as the one they have about the report that
    # arrives two days later. Folding them into one star would hide both.
    # A prescription order that has been checked, and by whom. The family's status line has said "Pharmacist
    # checking" since the first version; until now no pharmacist was named, registered or recorded. Rule
    # 65(11-A) also forbids substitution absolutely, so what was dispensed is what was prescribed or the order
    # does not go out at all.
    offered_at: Mapped[int | None] = mapped_column(Integer, nullable=True)        # when the current store was offered it
    tried: Mapped[list | None] = mapped_column(JSON, nullable=True)               # stores that let it pass, oldest first
    courier: Mapped[str] = mapped_column(String(16), default="")                  # "" store's own rider | "uh" Urban Health picks up
    pack: Mapped[dict | None] = mapped_column(JSON, nullable=True)                # {items:{sku:true}, bag: file id, bill: file id, amount}
    verified_by: Mapped[str | None] = mapped_column(String(32), nullable=True)   # the pharmacist's PartnerUser id
    verified_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    door_code: Mapped[str] = mapped_column(String(6), default="")                # shown to the family; the technician or rider enters it at the door
    sample_id: Mapped[str] = mapped_column(String(40), default="")               # barcode on the sample tube, scanned at collection and at the lab
    cancel_fee: Mapped[int] = mapped_column(Integer, default=0)
    rx_doctor: Mapped[str] = mapped_column(String(120), default="")              # prescriber, as written on it
    rx_reg_no: Mapped[str] = mapped_column(String(40), default="")               # their council registration
    rx_date: Mapped[str] = mapped_column(String(10), default="")                 # the date on the prescription
    verify_note: Mapped[str] = mapped_column(EncText("orders.verify_note"), default="")
    visit_rating: Mapped[int | None] = mapped_column(Integer, nullable=True)
    visit_tags: Mapped[list] = mapped_column(JSON, default=list)
    visit_note: Mapped[str] = mapped_column(EncText("orders.visit_note"), default="")
    created: Mapped[int] = mapped_column(Integer, default=now, index=True)
    household: Mapped[Household] = relationship(back_populates="orders")
    store: Mapped[Store] = relationship()


class Plan(Base):
    __tablename__ = "plans"
    code: Mapped[str] = mapped_column(String(24), primary_key=True)
    name: Mapped[str] = mapped_column(String(60))
    price_month: Mapped[int] = mapped_column(Integer, default=0)  # INR
    price_year: Mapped[int] = mapped_column(Integer, default=0)
    members: Mapped[int] = mapped_column(Integer, default=5)
    features: Mapped[list] = mapped_column(JSON, default=list)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    sort: Mapped[int] = mapped_column(Integer, default=0)


class Subscription(Base):
    __tablename__ = "subscriptions"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("sub"))
    household_id: Mapped[str] = mapped_column(ForeignKey("households.id"), index=True)
    plan: Mapped[str] = mapped_column(String(24))
    period: Mapped[str] = mapped_column(String(8), default="month")
    amount: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="active")  # pending | active | cancelled | failed
    provider: Mapped[str] = mapped_column(String(16), default="demo")  # demo | razorpay
    provider_ref: Mapped[str] = mapped_column(String(80), default="")
    started: Mapped[int] = mapped_column(Integer, default=now)
    renews: Mapped[int | None] = mapped_column(Integer, nullable=True)
    invoice_no: Mapped[str] = mapped_column(String(32), default="")


class Seasonal(Base):
    """Seasonal disease advisories shown on Home by month and region."""

    __tablename__ = "seasonal"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("sz"))
    region: Mapped[str] = mapped_column(String(40), default="IN")  # IN or a state code (TS, KA …)
    months: Mapped[list] = mapped_column(JSON, default=list)  # [6,7,8,9]
    disease: Mapped[str] = mapped_column(String(80))
    emoji: Mapped[str] = mapped_column(String(8), default="🦟")
    risk: Mapped[str] = mapped_column(String(12), default="medium")  # low | medium | high
    summary: Mapped[str] = mapped_column(String(300), default="")
    symptoms: Mapped[list] = mapped_column(JSON, default=list)
    prevention: Mapped[list] = mapped_column(JSON, default=list)
    see_doctor: Mapped[str] = mapped_column(String(300), default="")
    source: Mapped[str] = mapped_column(String(120), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated: Mapped[int] = mapped_column(Integer, default=now)


class Video(Base):
    """First-aid teaching videos from official organisations, embedded from YouTube (never downloaded)."""

    __tablename__ = "videos"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("v"))
    topic: Mapped[str] = mapped_column(String(40), index=True)
    title: Mapped[str] = mapped_column(String(160))
    channel: Mapped[str] = mapped_column(String(80))
    yt: Mapped[str] = mapped_column(String(16))
    lang: Mapped[str] = mapped_column(String(8), default="en")
    minutes: Mapped[float] = mapped_column(Float, default=0)
    source: Mapped[str] = mapped_column(String(240), default="")
    verified: Mapped[bool] = mapped_column(Boolean, default=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    sort: Mapped[int] = mapped_column(Integer, default=0)


class Admin(Base):
    __tablename__ = "admins"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(EncText("admins.email"))                                  # encrypted; email_ix
    email_ix: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    phone_ix: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    phone: Mapped[str] = mapped_column(EncText("admins.phone"), default="")   # E.164; signs in with this or the email
    fails: Mapped[int] = mapped_column(Integer, default=0)        # wrong passwords in a row
    locked_until: Mapped[int] = mapped_column(Integer, default=0)
    session_epoch: Mapped[int] = mapped_column(Integer, default=0)   # bump to sign out everywhere
    summary: Mapped[bool] = mapped_column(Boolean, default=True)      # morning summary by email
    pw_hash: Mapped[str] = mapped_column(String(160))
    role: Mapped[str] = mapped_column(String(16), default="owner")  # owner | ops | content
    totp_secret: Mapped[str] = mapped_column(String(200), default="")   # authenticator app, sealed with the app key
    totp_step: Mapped[int] = mapped_column(Integer, default=0)          # last code's time step: a code works once
    created: Mapped[int] = mapped_column(Integer, default=now)
    last_login: Mapped[int | None] = mapped_column(Integer, nullable=True)


class VerifyDecision(Base):
    """One decision in the partner approval queue (Admin › Partners › Verification): who looked at which partner,
    what they ticked as checked, and what they decided — approve, reject (with the reason the partner is sent),
    ask for more information, or the partner sending a new document. Never edited; the newest row is the state."""

    __tablename__ = "verify_decisions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    subject: Mapped[str] = mapped_column(String(48), index=True)     # store:<id> | user:<id> | app:<id>
    name: Mapped[str] = mapped_column(String(160), default="")
    decision: Mapped[str] = mapped_column(String(16))                 # approve | approve1 | reject | info | resubmitted
    reason: Mapped[str] = mapped_column(String(600), default="")
    checks: Mapped[list | None] = mapped_column(JSON, nullable=True)  # the manual checks the admin ticked
    by: Mapped[str] = mapped_column(String(160), default="")
    t: Mapped[int] = mapped_column(Integer, default=now, index=True)


class Audit(Base):
    __tablename__ = "audit"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    t: Mapped[int] = mapped_column(Integer, default=now, index=True)
    who: Mapped[str] = mapped_column(String(120), default="")
    what: Mapped[str] = mapped_column(String(200))
    detail: Mapped[str] = mapped_column(Text, default="")


class AiCache(Base):
    """A day's insight for one person, keyed by the records it was made from. Expires after two days."""

    __tablename__ = "ai_cache"
    key: Mapped[str] = mapped_column(String(96), primary_key=True)
    household_id: Mapped[str] = mapped_column(String(32), index=True)
    t: Mapped[int] = mapped_column(Integer, default=now)
    value: Mapped[dict] = mapped_column(JSON, default=dict)


class AiJob(Base):
    """What was analysed (never the document itself): kind, source engine, timing, token cost. For the admin dashboard."""

    __tablename__ = "ai_jobs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    t: Mapped[int] = mapped_column(Integer, default=now, index=True)
    household_id: Mapped[str] = mapped_column(String(32), default="", index=True)
    kind: Mapped[str] = mapped_column(String(16))
    engine: Mapped[str] = mapped_column(String(24))
    ms: Mapped[int] = mapped_column(Integer, default=0)
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    findings: Mapped[int] = mapped_column(Integer, default=0)
    tin: Mapped[int] = mapped_column(Integer, default=0)   # input tokens
    tout: Mapped[int] = mapped_column(Integer, default=0)  # output tokens


class PerfSample(Base):
    """Anonymous page-speed beacons from the app (no identity, no content): how fast it opens on real phones."""

    __tablename__ = "perf_samples"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    t: Mapped[int] = mapped_column(Integer, default=now, index=True)
    kind: Mapped[str] = mapped_column(String(12), default="web")      # web | android | ios
    phone: Mapped[bool] = mapped_column(Boolean, default=False)
    ttfb: Mapped[int] = mapped_column(Integer, default=0)
    dcl: Mapped[int] = mapped_column(Integer, default=0)      # DOMContentLoaded (ms)
    load: Mapped[int] = mapped_column(Integer, default=0)     # window load (ms)
    ready: Mapped[int] = mapped_column(Integer, default=0)    # app booted (ms)
    lcp: Mapped[int] = mapped_column(Integer, default=0)
    cls: Mapped[int] = mapped_column(Integer, default=0)      # ×1000
    conn: Mapped[str] = mapped_column(String(12), default="")  # 4g / 3g / wifi hint
    sw: Mapped[bool] = mapped_column(Boolean, default=False)   # served by the service worker


# ---------------------------------------------------------------------------------------------------------------------
# Accounts: users, passkeys (WebAuthn), one-time codes, sessions and short-lived auth flows
class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("u"))
    email: Mapped[str | None] = mapped_column(EncText("users.email"), nullable=True)            # encrypted; looked up by email_ix
    phone: Mapped[str | None] = mapped_column(EncText("users.phone"), nullable=True)  # E.164, e.g. +919876543210 · encrypted; phone_ix
    email_ix: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)          # api/fieldcrypt.email_key
    phone_ix: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)          # api/fieldcrypt.phone_key
    name: Mapped[str] = mapped_column(EncText("users.name"), default="")
    pw_hash: Mapped[str] = mapped_column(String(200), default="")
    recovery_ix: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    recovery_phone: Mapped[str] = mapped_column(EncText("users.recovery_phone"), default="")     # a second, verified mobile that can also get sign-in codes
    pw_changed: Mapped[int | None] = mapped_column(Integer, nullable=True)
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    phone_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    two_step: Mapped[bool] = mapped_column(Boolean, default=False)  # password sign-in also needs a one-time code
    totp_secret: Mapped[str] = mapped_column(String(200), default="")   # authenticator app (sealed with the app key); empty = off
    totp_step: Mapped[int] = mapped_column(Integer, default=0)          # last accepted time step, so a code works once
    webauthn_id: Mapped[str] = mapped_column(String(64), default=lambda: uuid.uuid4().hex)  # opaque user handle
    household_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    member_id: Mapped[str | None] = mapped_column(String(32), nullable=True)  # which family profile is 'me' for this account
    name_changed: Mapped[int | None] = mapped_column(Integer, nullable=True)  # the account name (as on Aadhaar) changes at most once a week
    role: Mapped[str] = mapped_column(String(12), default="member")  # admin | member | caregiver — what this sign-in may change in the family record
    aadhaar_verified: Mapped[int | None] = mapped_column(Integer, nullable=True)  # when identity was confirmed through DigiLocker (Aadhaar e-KYC)
    aadhaar_last4: Mapped[str] = mapped_column(String(4), default="")
    aadhaar_dob: Mapped[str] = mapped_column(String(10), default="")  # DD-MM-YYYY as printed on Aadhaar
    ref_code: Mapped[str] = mapped_column(String(12), default="", index=True)   # this person's invite code (THT-XXXXXX)
    referred_by: Mapped[str] = mapped_column(String(32), default="")           # user id of whoever invited them
    ref_rewarded: Mapped[int] = mapped_column(Integer, default=0)              # when the inviter's reward was granted
    contact_changed: Mapped[int] = mapped_column(Integer, default=0)           # a new email/mobile cannot reset the password for 24 h
    contact_changed_kind: Mapped[str] = mapped_column(String(8), default="")
    lang: Mapped[str] = mapped_column(String(5), default="en")                # app and reminder language: en | ta | te
    failed: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[int | None] = mapped_column(Integer, nullable=True)
    disabled: Mapped[bool] = mapped_column(Boolean, default=False)
    created: Mapped[int] = mapped_column(Integer, default=now)
    last_login: Mapped[int | None] = mapped_column(Integer, nullable=True)
    passkeys: Mapped[list["Passkey"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class Passkey(Base):
    __tablename__ = "passkeys"
    id: Mapped[str] = mapped_column(String(400), primary_key=True)  # credential id, base64url
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    public_key: Mapped[str] = mapped_column(Text)  # COSE key, base64url
    sign_count: Mapped[int] = mapped_column(Integer, default=0)
    transports: Mapped[list] = mapped_column(JSON, default=list)
    name: Mapped[str] = mapped_column(String(80), default="Passkey")
    backed_up: Mapped[bool] = mapped_column(Boolean, default=False)
    created: Mapped[int] = mapped_column(Integer, default=now)
    last_used: Mapped[int | None] = mapped_column(Integer, nullable=True)
    user: Mapped[User] = relationship(back_populates="passkeys")


class OtpCode(Base):
    __tablename__ = "otp_codes"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("c"))
    target: Mapped[str] = mapped_column(String(160), index=True)  # email or E.164 phone
    purpose: Mapped[str] = mapped_column(String(16))  # signin | signup | reset | verify | step
    code_hash: Mapped[str] = mapped_column(String(80))
    created: Mapped[int] = mapped_column(Integer, default=now)
    expires: Mapped[int] = mapped_column(Integer)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    used: Mapped[bool] = mapped_column(Boolean, default=False)
    ip: Mapped[str] = mapped_column(String(64), default="")


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)  # sha256 of the cookie token
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created: Mapped[int] = mapped_column(Integer, default=now)
    expires: Mapped[int] = mapped_column(Integer)
    last_seen: Mapped[int] = mapped_column(Integer, default=now)
    method: Mapped[str] = mapped_column(String(16), default="")  # passkey | password | otp
    ua: Mapped[str] = mapped_column(String(200), default="")
    ip: Mapped[str] = mapped_column(String(64), default="")


class AuthFlow(Base):
    """Server-side state for a multi-step sign-in (WebAuthn challenge, pending two-step)."""

    __tablename__ = "auth_flows"
    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))  # reg | auth | step
    challenge: Mapped[str] = mapped_column(String(200), default="")
    user_id: Mapped[str] = mapped_column(String(32), default="")
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    expires: Mapped[int] = mapped_column(Integer)


class HouseholdStateHistory(Base):
    """Every previous version of a family's record, kept for 30 days, so a bad sync from one device can always be undone."""

    __tablename__ = "household_state_history"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    household_id: Mapped[str] = mapped_column(String(32), index=True)
    version: Mapped[int] = mapped_column(Integer)
    blob: Mapped[bytes] = mapped_column(LargeBinary)
    sect: Mapped[dict] = mapped_column(JSON, default=dict)
    size: Mapped[int] = mapped_column(Integer, default=0)
    updated_by: Mapped[str] = mapped_column(String(32), default="")
    t: Mapped[int] = mapped_column(Integer, default=now, index=True)


class HouseholdState(Base):
    """The family's app data (profiles, results, medicines, cards...) as one encrypted JSON blob per household, so every
    signed-in family member sees the same records on every device. Files (photos, PDFs) are not included."""

    __tablename__ = "household_state"
    household_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, default=0)
    blob: Mapped[bytes] = mapped_column(LargeBinary)          # AES-GCM(zlib(JSON))
    sect: Mapped[dict] = mapped_column(JSON, default=dict)   # section -> last-changed timestamp (ms), for merging
    size: Mapped[int] = mapped_column(Integer, default=0)
    updated: Mapped[int] = mapped_column(Integer, default=now, onupdate=now)
    updated_by: Mapped[str] = mapped_column(String(32), default="")


class Invite(Base):
    """A family member's invitation to create their own account for an existing profile."""

    __tablename__ = "invites"
    token: Mapped[str] = mapped_column(String(48), primary_key=True)
    household_id: Mapped[str] = mapped_column(String(32), index=True)
    member_id: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(80), default="")
    contact: Mapped[str] = mapped_column(String(160), default="")
    by_user: Mapped[str] = mapped_column(String(32), default="")
    created: Mapped[int] = mapped_column(Integer, default=now)
    expires: Mapped[int] = mapped_column(Integer)
    used_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    role: Mapped[str] = mapped_column(String(12), default="member")  # what the joining sign-in becomes: member | caregiver
    used: Mapped[int | None] = mapped_column(Integer, nullable=True)


class StoredFile(Base):
    """A family's document (report, prescription, card scan), encrypted. Bytes live in the bucket or, without one, here."""

    __tablename__ = "files"
    household_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    file_id: Mapped[str] = mapped_column(String(48), primary_key=True)
    size: Mapped[int] = mapped_column(Integer, default=0)
    mime: Mapped[str] = mapped_column(String(80), default="application/octet-stream")
    name: Mapped[str] = mapped_column(String(160), default="")
    where: Mapped[str] = mapped_column(String(8), default="db")      # db | s3
    blob: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    by_user: Mapped[str] = mapped_column(String(32), default="")
    created: Mapped[int] = mapped_column(Integer, default=now)
    updated: Mapped[int] = mapped_column(Integer, default=now)


class ShareLink(Base):
    """Time-limited link to one document, for a doctor who does not use the app."""

    __tablename__ = "share_links"
    token: Mapped[str] = mapped_column(String(48), primary_key=True)
    household_id: Mapped[str] = mapped_column(String(32), index=True)
    file_id: Mapped[str] = mapped_column(String(48))
    label: Mapped[str] = mapped_column(String(160), default="")
    by_user: Mapped[str] = mapped_column(String(32), default="")
    created: Mapped[int] = mapped_column(Integer, default=now)
    expires: Mapped[int] = mapped_column(Integer)
    views: Mapped[int] = mapped_column(Integer, default=0)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)


class PushSub(Base):
    """A browser's Web Push subscription for one account."""

    __tablename__ = "push_subs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("ps"))
    user_id: Mapped[str] = mapped_column(String(32), index=True)
    household_id: Mapped[str] = mapped_column(String(32), index=True)
    endpoint: Mapped[str] = mapped_column(Text)
    sub: Mapped[dict] = mapped_column(JSON)
    ua: Mapped[str] = mapped_column(String(200), default="")
    created: Mapped[int] = mapped_column(Integer, default=now)
    failures: Mapped[int] = mapped_column(Integer, default=0)


class RtcPeer(Base):
    """Who is on a call and which container their socket is attached to.

    A WebSocket belongs to one process, so the signalling rooms could never be shared between containers —
    which is the other half of why the service ran with --max-instances 1. Presence lives here instead of in
    one process's memory, and the relay table below carries messages between containers."""

    __tablename__ = "rtc_peers"
    aid: Mapped[str] = mapped_column(String(40), primary_key=True)
    role: Mapped[str] = mapped_column(String(10), primary_key=True)
    instance: Mapped[str] = mapped_column(String(64), default="")
    seen: Mapped[int] = mapped_column(Integer, default=now, index=True)


class RtcRelay(Base):
    """Signalling messages for a peer attached to a different container.

    Signalling is a few dozen small messages while a call is set up; once the peers are connected, WebRTC is
    direct and this goes quiet. That volume does not justify Redis."""

    __tablename__ = "rtc_relay"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    aid: Mapped[str] = mapped_column(String(40), index=True)
    to_role: Mapped[str] = mapped_column(String(10))
    body: Mapped[str] = mapped_column(Text, default="")
    at: Mapped[int] = mapped_column(Integer, default=now, index=True)


class TrackPing(Base):
    """Where the agent is while they are travelling to a job.

    Only written between the agent setting off and the work being done, visible to one family, and swept 24
    hours after the job finishes. A position trail is the one piece of data here that belongs to an employee
    rather than a patient, and it is treated accordingly."""

    __tablename__ = "track_pings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(String(32), index=True)
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    accuracy: Mapped[float] = mapped_column(Float, default=0)
    heading: Mapped[float | None] = mapped_column(Float, nullable=True)
    at: Mapped[int] = mapped_column(Integer, default=now, index=True)


class TaskLock(Base):
    """A lease, so that when several containers are running only one of them performs a scheduled tick.

    Acquiring is one conditional UPDATE: a row is taken only if nobody holds it or the holder's lease has
    expired. That makes it safe without a second service to run — no Redis, no leader election — and a holder
    that dies simply loses the lease when it runs out rather than blocking the task forever."""

    __tablename__ = "task_locks"
    name: Mapped[str] = mapped_column(String(40), primary_key=True)
    holder: Mapped[str] = mapped_column(String(64), default="")
    until: Mapped[int] = mapped_column(Integer, default=0, index=True)
    ran_at: Mapped[int] = mapped_column(Integer, default=0)


class ReminderSent(Base):
    """Which reminder went out already (one per member, day, slot, kind)."""

    __tablename__ = "reminders_sent"
    key: Mapped[str] = mapped_column(String(120), primary_key=True)
    t: Mapped[int] = mapped_column(Integer, default=now, index=True)   # range-deleted every tick; without this it is a seq scan per minute


class ClientError(Base):
    """JavaScript errors reported by the app, so problems are seen before people complain."""

    __tablename__ = "client_errors"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("ce"))
    t: Mapped[int] = mapped_column(Integer, default=now)
    message: Mapped[str] = mapped_column(String(400), default="")
    stack: Mapped[str] = mapped_column(Text, default="")
    page: Mapped[str] = mapped_column(String(80), default="")
    ua: Mapped[str] = mapped_column(String(200), default="")
    version: Mapped[str] = mapped_column(String(16), default="")
    count: Mapped[int] = mapped_column(Integer, default=1)


class Setting(Base):
    """Small admin-editable values (clinical reviewer, announcements)."""

    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(48), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON, default=dict)
    updated: Mapped[int] = mapped_column(Integer, default=now, onupdate=now)


# ---- partner network: the lab / pharmacy / hospital side -----------------------------------------------------------------
class PartnerUser(Base):
    """A person at a partner store who signs in to the partner portal. Created by an admin; the store must be verified."""

    __tablename__ = "partner_users"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("pu"))
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"), index=True)
    email: Mapped[str] = mapped_column(EncText("partner_users.email"))                         # encrypted; looked up by email_ix
    name: Mapped[str] = mapped_column(String(80), default="")
    phone: Mapped[str] = mapped_column(EncText("partner_users.phone"), default="")
    email_ix: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    phone_ix: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    pw_hash: Mapped[str] = mapped_column(String(200), default="")
    role: Mapped[str] = mapped_column(String(16), default="staff")  # owner | staff | doctor
    reg_no: Mapped[str] = mapped_column(String(40), default="")     # doctors: NMC / state medical council registration
    specialty: Mapped[str] = mapped_column(String(60), default="")
    verified: Mapped[bool] = mapped_column(Boolean, default=False)   # doctors: registration checked by an admin
    languages: Mapped[str] = mapped_column(String(80), default="")     # doctors: languages they consult in, "Tamil, English"
    fee: Mapped[int] = mapped_column(Integer, default=0)               # doctors: OP consultation fee in rupees, shown when booking
    video_fee: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    rating: Mapped[float] = mapped_column(Float, default=0)          # technicians: what the families they visited said
    rating_n: Mapped[int] = mapped_column(Integer, default=0)
    must_change: Mapped[bool] = mapped_column(Boolean, default=True)
    created: Mapped[int] = mapped_column(Integer, default=now)
    last_login: Mapped[int | None] = mapped_column(Integer, nullable=True)
    invite_hash: Mapped[str] = mapped_column(String(64), default="")      # sha256 of the one-time join link; empty once used
    invite_exp: Mapped[int] = mapped_column(Integer, default=0)
    fails: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[int] = mapped_column(Integer, default=0)
    session_epoch: Mapped[int] = mapped_column(Integer, default=0)        # bump to sign out of every device
    last_device: Mapped[str] = mapped_column(String(80), default="")
    totp_secret: Mapped[str] = mapped_column(String(200), default="")
    totp_step: Mapped[int] = mapped_column(Integer, default=0)
    reg_doc: Mapped[str] = mapped_column(String(64), default="")      # stored file key of the registration certificate
    reg_expiry: Mapped[str] = mapped_column(String(10), default="")   # YYYY-MM-DD; verification lapses after it
    verify_by: Mapped[str] = mapped_column(String(120), default="")   # first admin who approved; a second, different one completes it
    pin_hash: Mapped[str] = mapped_column(String(200), default="")    # hospital desk: 6-digit PIN on a shared counter screen (api/hosdesk.py)
    pin_fails: Mapped[int] = mapped_column(Integer, default=0)
    pin_locked: Mapped[int] = mapped_column(Integer, default=0)
    staff_no: Mapped[str] = mapped_column(String(12), default="")     # the number on the staff badge, typed before the PIN
    timings: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # doctors: {"mon": [["09:00","13:00"]], ..., "leave": ["YYYY-MM-DD"]}


class Payout(Base):
    """One month of one partner's account, as it stood when somebody settled it.

    The monthly figures can always be recomputed from the orders, and `settlement_rows()` does. What cannot be
    recomputed is whether the money actually moved, when, by whom and against which bank reference — so that
    is what this table is for. One row per store per month; a month can only be settled once.

    Direction matters and is not cosmetic. Cash taken at a family's door is already in the partner's hands, so
    on that money the partner owes us the fee. Money paid online is in ours, so on that we owe them the rest.
    Most of this will be cash to begin with, so a ledger that only modelled one direction would be wrong in the
    common case."""

    __tablename__ = "payouts"
    __table_args__ = (Index("ix_payouts_store_month", "store_id", "month", unique=True),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("po"))
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"), index=True)
    month: Mapped[str] = mapped_column(String(7))               # YYYY-MM, IST
    orders_n: Mapped[int] = mapped_column(Integer, default=0)
    gross: Mapped[int] = mapped_column(Integer, default=0)      # what families paid, in rupees
    fee_pct: Mapped[float] = mapped_column(Float, default=0)    # the rate actually applied, frozen here
    fee: Mapped[int] = mapped_column(Integer, default=0)
    payable: Mapped[int] = mapped_column(Integer, default=0)    # we hold this and owe it to them
    due_from: Mapped[int] = mapped_column(Integer, default=0)   # they hold this and owe it to us
    net: Mapped[int] = mapped_column(Integer, default=0)        # payable - due_from; negative means they pay us
    status: Mapped[str] = mapped_column(String(12), default="paid")   # paid | written_off
    ref: Mapped[str] = mapped_column(String(60), default="")    # UTR or other bank reference
    note: Mapped[str] = mapped_column(String(300), default="")
    paid_at: Mapped[int] = mapped_column(Integer, default=now)
    paid_by: Mapped[str] = mapped_column(String(160), default="")


class HostOffer(Base):
    """One ring of one order at one partner: when it rang, how long they had, and what happened.

    The ranking that decides who rings first reads these (answer time, accept rate), and so does the partner's
    own "answer time today". Nothing about the patient is kept here."""

    __tablename__ = "host_offers"
    __table_args__ = (Index("ix_host_offers_store", "store_id", "offered_at"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(String(32), index=True)
    store_id: Mapped[str] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(16), default="medicine")
    offered_at: Mapped[int] = mapped_column(Integer, default=now)
    window: Mapped[int] = mapped_column(Integer, default=45)
    answered_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    outcome: Mapped[str] = mapped_column(String(12), default="ringing")   # ringing|accepted|auto|declined|missed|closed
    reason: Mapped[str] = mapped_column(String(40), default="")
    km: Mapped[float] = mapped_column(Float, default=0)


class Token(Base):
    """A place in a doctor's queue for one day — the OP counter, in a table.

    Walk-ins are most of Indian outpatient care and they are not appointments: there is no slot, only an
    order of arrival. A family with a confirmed appointment joins the same queue when they arrive, because
    one queue the counter can see beats two it has to reconcile in its head.

    The number restarts at 1 for each doctor each day, which is how every OP counter in the country already
    works and so is the number people will call out and look for on a board."""

    __tablename__ = "tokens"
    __table_args__ = (Index("ix_tokens_day", "store_id", "doctor_id", "day", "number"),
                      Index("ix_tokens_open", "store_id", "day", "state"))
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("tk"))
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"), index=True)
    doctor_id: Mapped[str] = mapped_column(String(32), index=True)       # the PartnerUser being queued for
    household_id: Mapped[str] = mapped_column(String(32), index=True)
    member_id: Mapped[str] = mapped_column(String(32), default="")
    member: Mapped[str] = mapped_column(EncText("tokens.member"), default="")
    phone: Mapped[str] = mapped_column(EncText("tokens.phone"), default="")
    phone_ix: Mapped[str] = mapped_column(String(40), default="", index=True)   # blind index (api/fieldcrypt.blind)
    why: Mapped[str] = mapped_column(EncText("tokens.why"), default="")
    day: Mapped[str] = mapped_column(String(10), default="")             # YYYY-MM-DD, IST
    number: Mapped[int] = mapped_column(Integer, default=0)
    kind: Mapped[str] = mapped_column(String(12), default="walkin")      # walkin | appointment
    appt_id: Mapped[str] = mapped_column(String(32), default="")
    state: Mapped[str] = mapped_column(String(10), default="waiting", index=True)  # waiting|called|in|done|skipped
    created: Mapped[int] = mapped_column(Integer, default=now)
    called_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    started_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    done_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    vitals: Mapped[dict | None] = mapped_column(EncJSON("tokens.vitals"), nullable=True)        # {bp, pulse, temp, weight, spo2, t, by}, taken at the desk
    paid: Mapped[str] = mapped_column(String(12), default="")               # cash | upi | card | online | "" (at the desk)
    priority: Mapped[str] = mapped_column(String(12), default="")           # "" | senior | pregnant | disability | emergency: called first
    wa: Mapped[bool] = mapped_column(Boolean, default=False)             # a walk-in said yes at the counter to token updates on WhatsApp
    priority_src: Mapped[str] = mapped_column(String(8), default="")        # "self": the patient said so (app, kiosk) · "desk": staff set or checked it


class RateHit(Base):
    """Rate-limit counters, shared across containers.

    The limiter used to be a dict in each process, which was exactly right while the service ran on one
    instance and wrong the moment it did not: eight sign-in attempts per container is eight times eight across
    eight containers, and the dict grew a key per attacking IP that nothing ever removed.

    The window is kept as the hit times themselves rather than a count and a start time, so it slides the way
    the in-memory deque did. A fixed window would let a burst at the boundary through at twice the rate, which
    on a sign-in endpoint is the whole thing one is trying to prevent."""

    __tablename__ = "rate_hits"
    k: Mapped[str] = mapped_column(String(100), primary_key=True)     # "<bucket>:<ip>"
    hits: Mapped[list] = mapped_column(JSON, default=list)            # unix seconds, inside the window
    seen: Mapped[int] = mapped_column(Integer, default=now, index=True)


class Appointment(Base):
    """A visit requested at a partner hospital or clinic; the partner confirms a slot, reschedules or declines."""

    __tablename__ = "appointments"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("ap"))
    household_id: Mapped[str] = mapped_column(String(32), index=True)
    member_id: Mapped[str] = mapped_column(String(32), default="")
    member_name: Mapped[str] = mapped_column(EncText("appointments.member_name"), default="")
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id"), index=True)
    kind: Mapped[str] = mapped_column(String(12), default="visit")  # visit | video
    date: Mapped[str] = mapped_column(String(10), default="")
    time: Mapped[str] = mapped_column(String(8), default="")
    why: Mapped[str] = mapped_column(EncText("appointments.why"), default="")
    doctor: Mapped[str] = mapped_column(String(80), default="")
    status: Mapped[str] = mapped_column(String(16), default="requested", index=True)  # requested | confirmed | rescheduled | declined | done | cancelled
    slot_date: Mapped[str] = mapped_column(String(10), default="")
    slot_time: Mapped[str] = mapped_column(String(8), default="")
    note: Mapped[str] = mapped_column(EncText("appointments.note"), default="")
    transcript: Mapped[list | None] = mapped_column(EncJSON("appointments.transcript"), nullable=True)   # [{who, t, text}] from the video consult
    rx: Mapped[dict | None] = mapped_column(EncJSON("appointments.rx"), nullable=True)           # {items:[{name,strength,form,frequency,duration,instructions,rx}], advice, doctor, t}
    summary: Mapped[str] = mapped_column(EncText("appointments.summary"), default="")                 # AI visit summary, for discussion with the doctor
    eye: Mapped[dict | None] = mapped_column(EncJSON("appointments.eye"), nullable=True)          # the eye exam written at this visit (api/eye.py)
    call_started: Mapped[int | None] = mapped_column(Integer, nullable=True)
    call_ended: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created: Mapped[int] = mapped_column(Integer, default=now)
    updated: Mapped[int] = mapped_column(Integer, default=now)
    # OP slot booking (api/opbook.py): the doctor by id, the fee, paying ahead, the pass shown at the kiosk.
    doctor_id: Mapped[str] = mapped_column(String(32), default="", index=True)
    fee: Mapped[int] = mapped_column(Integer, default=0)
    pay: Mapped[str] = mapped_column(String(16), default="")          # "" | desk | due | paid | refund_pending | refunded
    pay_ref: Mapped[str] = mapped_column(String(48), default="")      # Razorpay payment id
    refund: Mapped[int] = mapped_column(Integer, default=0)           # rupees refunded
    held_until: Mapped[int] = mapped_column(Integer, default=0)       # a slot held while the family pays
    pass_code: Mapped[str] = mapped_column(String(8), default="", index=True)
    priority: Mapped[str] = mapped_column(String(12), default="")     # "" | senior | pregnant | disability | emergency
    checked_in: Mapped[int] = mapped_column(Integer, default=0)
    rating: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rating_tags: Mapped[list | None] = mapped_column(JSON, nullable=True)
    rating_note: Mapped[str] = mapped_column(EncText("appointments.rating_note"), default="")


class Surprise(Base):
    """News one person chose to share: her pregnancy with her husband or parents, or a birth. The notification never carries
    the news itself; it is opened inside the app. Unopened ones are cancelled if she says the pregnancy ended."""
    __tablename__ = "surprises"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("sp"))
    household_id: Mapped[str] = mapped_column(String(32), index=True)
    from_person: Mapped[str] = mapped_column(String(32), index=True)
    from_user: Mapped[str] = mapped_column(String(32))
    to_user: Mapped[str] = mapped_column(String(32), index=True)
    kind: Mapped[str] = mapped_column(String(12), default="pregnancy")   # pregnancy | born
    way: Mapped[str] = mapped_column(String(12), default="gift")         # gift | countdown | inperson | card
    note: Mapped[str] = mapped_column(String(300), default="")
    extra: Mapped[dict | None] = mapped_column(JSON, nullable=True)      # born: {baby, name, dob, time, weight, hospital}
    deliver_at: Mapped[int] = mapped_column(Integer, default=now)
    delivered: Mapped[int | None] = mapped_column(Integer, nullable=True)
    opened: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reply: Mapped[str] = mapped_column(String(300), default="")
    status: Mapped[str] = mapped_column(String(10), default="active")    # active | cancelled | stopped
    created: Mapped[int] = mapped_column(Integer, default=now)


class Notice(Base):
    """Something that happened on the server side that the family should see: order status, report ready, visit confirmed, message."""

    __tablename__ = "notices"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    household_id: Mapped[str] = mapped_column(String(32), index=True)
    member_id: Mapped[str] = mapped_column(String(32), default="")
    kind: Mapped[str] = mapped_column(String(24))
    title: Mapped[str] = mapped_column(EncText("notices.title"))
    body: Mapped[str] = mapped_column(EncText("notices.body"), default="")
    ref: Mapped[dict] = mapped_column(JSON, default=dict)
    t: Mapped[int] = mapped_column(Integer, default=now, index=True)
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    to_user: Mapped[str] = mapped_column(String(32), default="")   # set: only this account sees it (sharing changed, you were removed)


class Message(Base):
    """A message between a family and a partner store (about an order, a booking or a visit). Attachments are file ids."""

    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    household_id: Mapped[str] = mapped_column(String(32), index=True)
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id"), index=True)
    sender: Mapped[str] = mapped_column(String(8))  # family | partner
    sender_name: Mapped[str] = mapped_column(EncText("messages.sender_name"), default="")
    text: Mapped[str] = mapped_column(EncText("messages.text"), default="")
    file_id: Mapped[str] = mapped_column(String(48), default="")
    t: Mapped[int] = mapped_column(Integer, default=now, index=True)
    read_family: Mapped[bool] = mapped_column(Boolean, default=False)
    read_partner: Mapped[bool] = mapped_column(Boolean, default=False)


class MedicalId(Base):
    """A member's lock-screen Medical ID: the few facts a first responder needs (blood group, allergies, conditions, medicines,
    emergency contacts), published at /m/<token> and as a QR code. The family turns it on per person and can rotate or
    switch it off any time; the payload is sealed with the data key at rest and only served while enabled."""

    __tablename__ = "medical_ids"
    token: Mapped[str] = mapped_column(String(40), primary_key=True)
    household_id: Mapped[str] = mapped_column(String(32), index=True)
    member_id: Mapped[str] = mapped_column(String(32), index=True)
    blob: Mapped[bytes] = mapped_column(LargeBinary)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    views: Mapped[int] = mapped_column(Integer, default=0)
    last_view: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created: Mapped[int] = mapped_column(Integer, default=now)
    updated: Mapped[int] = mapped_column(Integer, default=now)


class PartnerApplication(Base):
    """A lab, pharmacy or hospital asking to join from /partner → Apply. An admin reviews it; approving creates the store and
    the owner's sign-in."""

    __tablename__ = "partner_applications"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("pa"))
    kind: Mapped[str] = mapped_column(String(16))  # pharmacy | lab | hospital
    name: Mapped[str] = mapped_column(String(120))
    contact: Mapped[str] = mapped_column(String(80), default="")
    email: Mapped[str] = mapped_column(String(160), index=True)
    phone: Mapped[str] = mapped_column(String(24), default="")
    address: Mapped[str] = mapped_column(String(240), default="")
    area: Mapped[str] = mapped_column(String(80), default="")
    city: Mapped[str] = mapped_column(String(80), default="")
    pin: Mapped[str] = mapped_column(String(12), default="")
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    licence: Mapped[str] = mapped_column(String(64), default="")   # drug licence / NABL / clinical establishment registration
    gstin: Mapped[str] = mapped_column(String(20), default="")
    services: Mapped[str] = mapped_column(String(300), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(12), default="new", index=True)  # new | approved | declined
    store_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    decided_by: Mapped[str] = mapped_column(String(120), default="")
    decided_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ip: Mapped[str] = mapped_column(String(48), default="")
    created: Mapped[int] = mapped_column(Integer, default=now)


class Payment(Base):
    """A UPI payment the family makes by scanning our QR (plan upgrade or an order), confirmed by an admin against the bank
    statement. Razorpay payments go through the subscribe/webhook path instead; this is the manual UPI route."""

    __tablename__ = "payments"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("pay"))
    household_id: Mapped[str] = mapped_column(String(32), index=True)
    user_id: Mapped[str] = mapped_column(String(32), default="")
    kind: Mapped[str] = mapped_column(String(12))                       # plan | order
    ref: Mapped[str] = mapped_column(String(48), default="")            # "family:year" or an order id
    amount: Mapped[int] = mapped_column(Integer, default=0)             # INR
    account: Mapped[str] = mapped_column(String(16), default="")        # which UPI account was shown
    vpa: Mapped[str] = mapped_column(String(80), default="")
    note: Mapped[str] = mapped_column(String(40), default="")           # the reference the payer types / that is in the QR
    status: Mapped[str] = mapped_column(String(12), default="pending", index=True)  # pending | claimed | confirmed | rejected | expired
    utr: Mapped[str] = mapped_column(String(40), default="")
    payer: Mapped[str] = mapped_column(String(80), default="")
    claimed_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    decided_by: Mapped[str] = mapped_column(String(120), default="")
    decided_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    admin_note: Mapped[str] = mapped_column(String(300), default="")
    created: Mapped[int] = mapped_column(Integer, default=now, index=True)


class DeviceLink(Base):
    """A cloud wearable account (Fitbit today) linked to one family profile; tokens are sealed with the data key."""

    __tablename__ = "device_links"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("dl"))
    household_id: Mapped[str] = mapped_column(String(32), index=True)
    member_id: Mapped[str] = mapped_column(String(32), default="")
    user_id: Mapped[str] = mapped_column(String(32), default="")
    provider: Mapped[str] = mapped_column(String(16), default="fitbit")
    external_id: Mapped[str] = mapped_column(String(64), default="")
    blob: Mapped[bytes] = mapped_column(LargeBinary)              # sealed {access, refresh, expires, scope}
    last_sync: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created: Mapped[int] = mapped_column(Integer, default=now)


class ShopProduct(Base):
    """A Urban Health package or merchandise item (the hospital-bag package first). Price, MRP and stock live on the
    shop store's StoreItem with the same sku, so orders flow through the normal order machinery."""

    __tablename__ = "shop_products"
    sku: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    tagline: Mapped[str] = mapped_column(String(160), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    includes: Mapped[list] = mapped_column(JSON, default=list)      # [{group, name, qty}]
    sizes: Mapped[list] = mapped_column(JSON, default=list)         # e.g. ["S","M","L","XL"] for the mother's wear
    size_note: Mapped[str] = mapped_column(String(160), default="")
    image_key: Mapped[str] = mapped_column(String(80), default="")  # bucket key shop/<sku>.jpg
    badge: Mapped[str] = mapped_column(String(40), default="")
    ships_in: Mapped[str] = mapped_column(String(40), default="3–5 days")
    sort: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated: Mapped[int] = mapped_column(Integer, default=now)


class BagItem(Base):
    """One item on the hospital bag page (/hospital-bag): its price, its stock for each size or colour, and whether it
    is on sale. What the item is (name, group, quantity in the complete bag, choices) is defined in api/bagshop.py; the
    team changes price, stock and availability in Admin → Shop. A stock of None means "not counted yet"."""

    __tablename__ = "bag_items"
    id: Mapped[str] = mapped_column(String(24), primary_key=True)
    price: Mapped[int] = mapped_column(Integer)
    stock: Mapped[dict] = mapped_column(JSON, default=dict)        # {"": 40} or {"S": 10, "M": 12, ...}; a value of None is not counted
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated: Mapped[int] = mapped_column(Integer, default=now)
    updated_by: Mapped[str] = mapped_column(String(160), default="")


class BagChecklist(Base):
    """A family's packing list from /hospital-bag: what is in the bag, and the reminders (weeks 34 and 36) they asked
    for. Only the reminder dates are kept, never the due date itself."""

    __tablename__ = "bag_checklists"
    household_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    packed: Mapped[dict] = mapped_column(JSON, default=dict)       # {"nighty": true, "mcp": true}
    remind: Mapped[list] = mapped_column(JSON, default=list)       # [{"week": 34, "on": "2026-12-06"}]
    updated: Mapped[int] = mapped_column(Integer, default=now)


class Donor(Base):
    """A family member who opted in to be called for blood: group, where they are, when they last gave.
    Registered from Medical ID with explicit consent; hospitals see name, group and phone only after they respond."""

    __tablename__ = "donors"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("dn"))
    household_id: Mapped[str] = mapped_column(String(32), index=True)
    member_id: Mapped[str] = mapped_column(String(32), index=True)
    name: Mapped[str] = mapped_column(String(80), default="")
    group: Mapped[str] = mapped_column(String(4), index=True)
    phone: Mapped[str] = mapped_column(String(20), default="")
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    city: Mapped[str] = mapped_column(String(80), default="")
    last_donation: Mapped[str] = mapped_column(String(10), default="")
    sex: Mapped[str] = mapped_column(String(8), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    consent_t: Mapped[int] = mapped_column(Integer, default=now)
    updated: Mapped[int] = mapped_column(Integer, default=now)
    donations: Mapped[int] = mapped_column(Integer, default=0)
    paused_until: Mapped[str] = mapped_column(String(10), default="")   # YYYY-MM-DD: no asks before this day
    radius_km: Mapped[int] = mapped_column(Integer, default=15)           # how far a hospital may be to ask
    history: Mapped[list | None] = mapped_column(JSON, nullable=True)     # [{d, place, kind, by: you|hospital, req}]


class VisitShare(Base):
    """What a family chose to show the doctor for one OP visit: their summary, values, medicines and allergies.
    Sealed with the server key, kept only until the visit ends (or 8 hours), then deleted."""
    __tablename__ = "visit_share"
    token_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    store_id: Mapped[str] = mapped_column(String(32), index=True)
    household_id: Mapped[str] = mapped_column(String(32), index=True)
    blob: Mapped[bytes] = mapped_column(LargeBinary)
    expires: Mapped[int] = mapped_column(Integer, default=0)
    t: Mapped[int] = mapped_column(Integer, default=now)


class VisitRx(Base):
    """A prescription signed in the OP room (the video consult keeps its own on the appointment)."""
    __tablename__ = "visit_rx"
    token_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    store_id: Mapped[str] = mapped_column(String(32), index=True)
    household_id: Mapped[str] = mapped_column(String(32), index=True)
    member_id: Mapped[str] = mapped_column(String(32), default="")
    doctor_id: Mapped[str] = mapped_column(String(32), index=True)
    rx: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    t: Mapped[int] = mapped_column(Integer, default=now)


class QueueLate(Base):
    """A doctor running late today, set at the OP counter. Shown on every waiting family's token and on the waiting-room screen."""
    __tablename__ = "queue_late"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("ql"))
    store_id: Mapped[str] = mapped_column(String(32), index=True)
    doctor_id: Mapped[str] = mapped_column(String(32), index=True)
    day: Mapped[str] = mapped_column(String(10), index=True)
    minutes: Mapped[int] = mapped_column(Integer, default=0)
    t: Mapped[int] = mapped_column(Integer, default=now)


class DeskDevice(Base):
    """A PC the hospital owner approved for the shared desk (api/hosdesk.py). The signed device token names this row;
    a token whose row is missing or revoked is refused, so a stolen or retired PC can be removed at once."""
    __tablename__ = "desk_devices"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)              # the "d" in the device token
    store_id: Mapped[str] = mapped_column(String(32), index=True)
    name: Mapped[str] = mapped_column(String(40), default="Front desk")
    approved_by: Mapped[str] = mapped_column(String(32), default="")
    created: Mapped[int] = mapped_column(Integer, default=now)
    last_seen: Mapped[int] = mapped_column(Integer, default=0)
    last_user: Mapped[str] = mapped_column(String(32), default="")
    revoked: Mapped[int] = mapped_column(Integer, default=0)                   # when it was removed, 0 while approved
    revoked_by: Mapped[str] = mapped_column(String(32), default="")


class UnitRequest(Base):
    """A hospital asking a blood bank for units for a patient (board 12). The bank answers with what it can give."""
    __tablename__ = "unit_requests"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("ur"))
    from_store: Mapped[str] = mapped_column(String(32), index=True)     # the hospital (or a family, later)
    to_store: Mapped[str] = mapped_column(String(32), index=True)       # the blood bank
    created_by: Mapped[str] = mapped_column(String(32), default="")
    group: Mapped[str] = mapped_column(String(4))
    component: Mapped[str] = mapped_column(String(12), default="whole")
    units: Mapped[int] = mapped_column(Integer, default=1)
    given: Mapped[int] = mapped_column(Integer, default=0)
    reason: Mapped[str] = mapped_column(String(80), default="")        # "Delivery", "Accident · ICU", "Planned surgery"
    need_by: Mapped[str] = mapped_column(String(40), default="")       # "tonight", "surgery at 1 PM"
    urgent: Mapped[bool] = mapped_column(Boolean, default=False)
    patient: Mapped[str] = mapped_column(String(40), default="")
    doctor: Mapped[str] = mapped_column(String(60), default="")
    status: Mapped[str] = mapped_column(String(12), default="new", index=True)   # new | confirmed | partial | declined | packed | sent | cancelled
    reply_by: Mapped[int] = mapped_column(Integer, default=0)
    created: Mapped[int] = mapped_column(Integer, default=now)
    updated: Mapped[int] = mapped_column(Integer, default=now)


class BloodStock(Base):
    """Units on the shelf at a blood bank, per group and component. Counted by the bank; shown on its Requests page."""
    __tablename__ = "blood_stock"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("bs"))
    store_id: Mapped[str] = mapped_column(String(32), index=True)
    group: Mapped[str] = mapped_column(String(4))
    component: Mapped[str] = mapped_column(String(12), default="whole")
    units: Mapped[int] = mapped_column(Integer, default=0)
    updated: Mapped[int] = mapped_column(Integer, default=now)
    batches: Mapped[list | None] = mapped_column(JSON, nullable=True)   # [{"n": 4, "exp": "2026-12-01"}] — expiry per batch of bags


class BloodCamp(Base):
    """A donation camp a blood bank runs: where, when, how many slots. Donors nearby are told and book a slot."""
    __tablename__ = "blood_camps"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("bc"))
    store_id: Mapped[str] = mapped_column(String(32), index=True)
    day: Mapped[str] = mapped_column(String(10), index=True)
    start: Mapped[str] = mapped_column(String(5), default="09:00")
    end: Mapped[str] = mapped_column(String(5), default="14:00")
    place: Mapped[str] = mapped_column(String(120), default="")
    address: Mapped[str] = mapped_column(String(240), default="")
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    slots: Mapped[int] = mapped_column(Integer, default=40)
    booked: Mapped[list] = mapped_column(JSON, default=list)          # [{"donor": id, "t": ts}]
    notified: Mapped[int] = mapped_column(Integer, default=0)
    cancelled: Mapped[bool] = mapped_column(Boolean, default=False)
    created: Mapped[int] = mapped_column(Integer, default=now)


class BloodRequest(Base):
    """Raised only by verified hospitals / blood banks (partner portal). Matching donors nearby are notified."""

    __tablename__ = "blood_requests"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("br"))
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id"), index=True)
    created_by: Mapped[str] = mapped_column(String(32), default="")
    patient: Mapped[str] = mapped_column(String(40), default="")     # first name or "patient"
    group: Mapped[str] = mapped_column(String(4), index=True)
    component: Mapped[str] = mapped_column(String(12), default="whole")  # whole | platelets | plasma | rbc
    units: Mapped[int] = mapped_column(Integer, default=1)
    urgency: Mapped[str] = mapped_column(String(10), default="24h")   # now | 24h | 72h
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    hospital: Mapped[str] = mapped_column(String(120), default="")
    address: Mapped[str] = mapped_column(String(240), default="")
    ward: Mapped[str] = mapped_column(String(80), default="")
    phone: Mapped[str] = mapped_column(String(20), default="")
    notes: Mapped[str] = mapped_column(String(300), default="")
    radius_km: Mapped[int] = mapped_column(Integer, default=25)
    status: Mapped[str] = mapped_column(String(12), default="open", index=True)  # open | fulfilled | closed | expired
    notified: Mapped[int] = mapped_column(Integer, default=0)
    expires: Mapped[int] = mapped_column(Integer)
    created: Mapped[int] = mapped_column(Integer, default=now)
    updated: Mapped[int] = mapped_column(Integer, default=now)


class DonorResponse(Base):
    """A donor's answer to a request and, once accepted, their live position on the way."""

    __tablename__ = "donor_responses"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("dr"))
    request_id: Mapped[str] = mapped_column(ForeignKey("blood_requests.id", ondelete="CASCADE"), index=True)
    donor_id: Mapped[str] = mapped_column(String(32), index=True)
    household_id: Mapped[str] = mapped_column(String(32), index=True)
    status: Mapped[str] = mapped_column(String(12), default="offered")  # offered | accepted | declined | on_way | arrived | donated | withdrawn
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    eta_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    loc_t: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created: Mapped[int] = mapped_column(Integer, default=now)
    updated: Mapped[int] = mapped_column(Integer, default=now)

class SosAlert(Base):
    """One SOS press: who, where (updated while the alert is open), what was sent, and a public token for the live page."""

    __tablename__ = "sos_alerts"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("sos"))
    household_id: Mapped[str] = mapped_column(String(32), index=True)
    token: Mapped[str] = mapped_column(String(48), unique=True, index=True)
    member_id: Mapped[str] = mapped_column(String(32), default="")
    name: Mapped[str] = mapped_column(String(80), default="")
    data: Mapped[dict] = mapped_column(JSON, default=dict)        # medical summary + contacts (names, channels), phone of the person
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    acc: Mapped[int | None] = mapped_column(Integer, nullable=True)
    trail: Mapped[list] = mapped_column(JSON, default=list)       # [[t, lat, lng]] last 50 positions
    sent: Mapped[list] = mapped_column(JSON, default=list)        # [{n, channel, ok}]
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created: Mapped[int] = mapped_column(Integer, default=now)
    updated: Mapped[int] = mapped_column(Integer, default=now)
    ended: Mapped[int | None] = mapped_column(Integer, nullable=True)


class SharedSummary(Base):
    """A time-limited link to a person's doctor summary (one page: allergies, medicines, results, readings, contacts), sealed at rest."""

    __tablename__ = "shared_summaries"
    token: Mapped[str] = mapped_column(String(48), primary_key=True)
    household_id: Mapped[str] = mapped_column(String(32), index=True)
    member_id: Mapped[str] = mapped_column(String(32), default="")
    name: Mapped[str] = mapped_column(String(80), default="")
    label: Mapped[str] = mapped_column(String(160), default="")
    blob: Mapped[bytes] = mapped_column(LargeBinary)            # sealed HTML
    by_user: Mapped[str] = mapped_column(String(32), default="")
    created: Mapped[int] = mapped_column(Integer, default=now)
    expires: Mapped[int] = mapped_column(Integer)
    views: Mapped[int] = mapped_column(Integer, default=0)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)


class Phrase(Base):
    """A UI string the app met on a phone in Hindi/Telugu mode that the phrase table did not cover. Translated in the background
    (Gemini), then served by /api/v1/i18n to every device — so the app's coverage grows on its own instead of waiting for a release."""

    __tablename__ = "phrases"
    en: Mapped[str] = mapped_column(String(200), primary_key=True)
    hi: Mapped[str] = mapped_column(String(400), default="")
    te: Mapped[str] = mapped_column(String(400), default="")
    src: Mapped[str] = mapped_column(String(12), default="auto")      # auto (model) | reviewed (a doctor / translator signed off)
    created: Mapped[int] = mapped_column(Integer, default=now)
    done: Mapped[int] = mapped_column(Integer, default=0)             # when the translation landed (0 = still pending)
    tries: Mapped[int] = mapped_column(Integer, default=0)

    __table_args__ = (Index("ix_phrases_pending", "done", "tries", "created"),)   # the pending-work scan on every /i18n call


# ---- Phase 0: per-person health records with server-side access control ----------------------------------------------
# The household blob above gives every signed-in member the whole family. These tables give each person their own
# record and decide, on the server, what anyone else may read: an adult owns their profile and grants others a level
# (Medical ID / Summary / Everything); women's health is a separate switch; dependents (no phone) are run by guardians.
class Person(Base):
    __tablename__ = "people"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("p"))
    household_id: Mapped[str] = mapped_column(String(32), index=True)
    owner_user: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)   # the adult's own login; None for a dependent
    name: Mapped[str] = mapped_column(EncText("people.name"), default="")
    color: Mapped[str] = mapped_column(String(9), default="#0A84FF")
    blob: Mapped[bytes] = mapped_column(LargeBinary)          # encrypted profile: dob, sex, blood, height, weight, donated, allergies...
    created: Mapped[int] = mapped_column(Integer, default=now)
    updated: Mapped[int] = mapped_column(Integer, default=now, onupdate=now)
    removed: Mapped[int | None] = mapped_column(Integer, nullable=True)   # dependents removed are kept 30 days
    abha_hash: Mapped[str] = mapped_column(String(64), default="", index=True)   # one Health ID per person, app-wide


class Guardian(Base):
    __tablename__ = "person_guardians"
    person_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(32), primary_key=True, index=True)


class Grant(Base):
    """What one adult lets another household member see. No row means Medical ID only."""
    __tablename__ = "person_grants"
    person_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(32), primary_key=True, index=True)
    level: Mapped[str] = mapped_column(String(10), default="medid")      # medid | summary | all
    womens: Mapped[bool] = mapped_column(Boolean, default=False)
    updated: Mapped[int] = mapped_column(Integer, default=now, onupdate=now)


class HealthRecord(Base):
    """One encrypted item about one person: a report, a medicine, a dose, an emergency contact, pregnancy, a kick
    session, a cycle day. `kind` decides which access level may read it."""
    __tablename__ = "health_records"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("r"))
    person_id: Mapped[str] = mapped_column(String(32), index=True)
    kind: Mapped[str] = mapped_column(String(12), index=True)
    blob: Mapped[bytes] = mapped_column(LargeBinary)
    file_id: Mapped[str] = mapped_column(String(40), default="")
    day: Mapped[str] = mapped_column(String(10), default="", index=True)   # YYYY-MM-DD for dated items (doses, kicks, cycle)
    by_user: Mapped[str] = mapped_column(String(32), default="")
    created: Mapped[int] = mapped_column(Integer, default=now)
    updated: Mapped[int] = mapped_column(Integer, default=now, onupdate=now)


class LinkCode(Base):
    """A 6-digit family code shown on the organiser's phone: works once, for 60 seconds. Only its hash is stored."""
    __tablename__ = "link_codes"
    code_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    household_id: Mapped[str] = mapped_column(String(32), index=True)
    by_user: Mapped[str] = mapped_column(String(32), index=True)
    created: Mapped[int] = mapped_column(Integer, default=now)
    expires: Mapped[int] = mapped_column(Integer)
    used_by: Mapped[str | None] = mapped_column(String(32), nullable=True)


class HouseholdInvite(Base):
    __tablename__ = "household_invites"
    token: Mapped[str] = mapped_column(String(48), primary_key=True)
    household_id: Mapped[str] = mapped_column(String(32), index=True)
    contact: Mapped[str] = mapped_column(String(160), default="")
    relation: Mapped[str] = mapped_column(String(40), default="")
    by_user: Mapped[str] = mapped_column(String(32), default="")
    created: Mapped[int] = mapped_column(Integer, default=now)
    expires: Mapped[int] = mapped_column(Integer)
    used_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    name: Mapped[str] = mapped_column(String(80), default="")
    sent_at: Mapped[int] = mapped_column(Integer, default=0)
    sends: Mapped[int] = mapped_column(Integer, default=1)
    opened: Mapped[int] = mapped_column(Integer, default=0)
    person_id: Mapped[str] = mapped_column(String(32), default="")      # handing a dependent their own account
    rel_ok: Mapped[int] = mapped_column(Integer, default=0)             # the joiner confirmed the relation


class DoctorShare(Base):
    """A time-limited page for a doctor: chosen reports, trends, medicines and the Medical ID of one person."""
    __tablename__ = "doctor_shares"
    token: Mapped[str] = mapped_column(String(48), primary_key=True)
    person_id: Mapped[str] = mapped_column(String(32), index=True)
    by_user: Mapped[str] = mapped_column(String(32), default="")
    scope: Mapped[dict] = mapped_column(JSON, default=dict)
    expires: Mapped[int] = mapped_column(Integer)
    views: Mapped[int] = mapped_column(Integer, default=0)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)
    created: Mapped[int] = mapped_column(Integer, default=now)


class SecurityEvent(Base):
    """Sign-ins, wrong passwords, lockouts, contact changes. Kept 400 days (CERT-In asks for 180). No health data."""
    __tablename__ = "security_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(32), default="", index=True)
    kind: Mapped[str] = mapped_column(String(24), index=True)
    ip_hash: Mapped[str] = mapped_column(String(24), default="")
    device: Mapped[str] = mapped_column(String(80), default="")
    t: Mapped[int] = mapped_column(Integer, default=now, index=True)


class ErrorEvent(Base):
    """A crash in the app or on the server: where, what, how often. Never request bodies or health data."""
    __tablename__ = "error_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sig: Mapped[str] = mapped_column(String(40), index=True)
    side: Mapped[str] = mapped_column(String(8), default="web")
    where: Mapped[str] = mapped_column(String(120), default="")
    message: Mapped[str] = mapped_column(String(300), default="")
    count: Mapped[int] = mapped_column(Integer, default=1)
    first: Mapped[int] = mapped_column(Integer, default=now)
    last: Mapped[int] = mapped_column(Integer, default=now)
    alerted: Mapped[int] = mapped_column(Integer, default=0)


class UsageDay(Base):
    """Which screens are opened, counted per day. No user, no device, no health data."""
    __tablename__ = "usage_days"
    day: Mapped[str] = mapped_column(String(10), primary_key=True)
    screen: Mapped[str] = mapped_column(String(32), primary_key=True)
    n: Mapped[int] = mapped_column(Integer, default=0)


class SearchToken(Base):
    """Blind search index: keyed hashes of word prefixes, never the words. Lets search scale without decrypting records."""
    __tablename__ = "search_tokens"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    person_id: Mapped[str] = mapped_column(String(32), index=True)
    record_id: Mapped[str] = mapped_column(String(32), index=True)
    tok: Mapped[str] = mapped_column(String(24), index=True)
    __table_args__ = (Index("ix_search_person_tok", "person_id", "tok"),)


class ProfileChange(Base):
    """Who changed identity details, when and from which device. Field names only, never the values (DPDP audit)."""
    __tablename__ = "profile_changes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(32), index=True)
    person_id: Mapped[str] = mapped_column(String(32), default="")
    fields: Mapped[str] = mapped_column(String(200), default="")
    device: Mapped[str] = mapped_column(String(80), default="")
    t: Mapped[int] = mapped_column(Integer, default=now)


class ConsentLog(Base):
    """What each account agreed to, which version, when, and how (DPDP Act 2023 s.6: consent must be demonstrable).
    Rows are never edited; a withdrawal is a new row."""
    __tablename__ = "consent_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(32), index=True)
    kind: Mapped[str] = mapped_column(String(24))          # terms | privacy | health_data | marketing
    version: Mapped[str] = mapped_column(String(16))
    granted: Mapped[bool] = mapped_column(Boolean, default=True)
    via: Mapped[str] = mapped_column(String(16), default="")   # password | google | app
    ip_hash: Mapped[str] = mapped_column(String(64), default="")
    t: Mapped[int] = mapped_column(Integer, default=now, index=True)


class AccessLog(Base):
    __tablename__ = "access_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    person_id: Mapped[str] = mapped_column(String(32), index=True)
    user_id: Mapped[str] = mapped_column(String(32))
    what: Mapped[str] = mapped_column(String(60))
    t: Mapped[int] = mapped_column(Integer, default=now, index=True)


class NoticeMark(Base):
    """Per-account read / cleared state, so one person clearing their bell does not clear everyone's."""
    __tablename__ = "notice_marks"
    user_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    notice_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    cleared: Mapped[bool] = mapped_column(Boolean, default=False)


class NoticePref(Base):
    """Which kinds of notification an account wants on the phone. The inbox always keeps them."""
    __tablename__ = "notice_prefs"
    user_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    prefs: Mapped[dict] = mapped_column(JSON, default=dict)


class Approval(Base):
    """A risky admin action waiting for a second admin. The asker can never approve their own request."""
    __tablename__ = "approvals"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("ap"))
    kind: Mapped[str] = mapped_column(String(16), index=True)            # refund | export | role | payout
    ref: Mapped[str] = mapped_column(String(64), default="")
    amount: Mapped[int] = mapped_column(Integer, default=0)
    payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    title: Mapped[str] = mapped_column(String(200), default="")
    reason: Mapped[str] = mapped_column(String(400), default="")
    asked_by: Mapped[str] = mapped_column(String(120), default="")
    status: Mapped[str] = mapped_column(String(12), default="waiting", index=True)   # waiting | approved | declined | expired
    decided_by: Mapped[str] = mapped_column(String(120), default="")
    decided_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    note: Mapped[str] = mapped_column(String(400), default="")
    created: Mapped[int] = mapped_column(Integer, default=now)
    expires: Mapped[int] = mapped_column(Integer, default=lambda: now() + 86400)


class Complaint(Base):
    """A family's complaint about an order. The deadline is set by the kind of problem, not by who is free."""
    __tablename__ = "complaints"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("cm"))
    household_id: Mapped[str] = mapped_column(String(32), index=True)
    user_id: Mapped[str] = mapped_column(String(32), default="")
    order_id: Mapped[str] = mapped_column(String(32), default="", index=True)
    kind: Mapped[str] = mapped_column(String(24), default="other")
    text: Mapped[str] = mapped_column(Text, default="")
    lang: Mapped[str] = mapped_column(String(4), default="en")
    status: Mapped[str] = mapped_column(String(12), default="open", index=True)      # open | answered | resolved
    due: Mapped[int] = mapped_column(Integer, default=0, index=True)
    thread: Mapped[list | None] = mapped_column(JSON, nullable=True)                 # [{by, text, t}]
    resolved_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created: Mapped[int] = mapped_column(Integer, default=now)


class QualityFlag(Base):
    """Something about a lab's report that a person should look at. Raised automatically when the report arrives."""
    __tablename__ = "quality_flags"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[str] = mapped_column(String(32), index=True)
    order_id: Mapped[str] = mapped_column(String(32), default="")
    kind: Mapped[str] = mapped_column(String(24))          # late | copied | unsigned | not_medical | sample
    serious: Mapped[bool] = mapped_column(Boolean, default=False)
    text: Mapped[str] = mapped_column(String(300), default="")
    file_hash: Mapped[str] = mapped_column(String(64), default="", index=True)
    status: Mapped[str] = mapped_column(String(12), default="open", index=True)   # open | resolved
    created: Mapped[int] = mapped_column(Integer, default=now, index=True)


class CatalogMed(Base):
    """The one shared medicine list every pharmacy prices against. Facts and photos are checked once, here."""
    __tablename__ = "catalog_meds"
    sku: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    salt: Mapped[str] = mapped_column(String(160), default="")
    form: Mapped[str] = mapped_column(String(120), default="")       # "500 mg tablets · strip of 15"
    cat: Mapped[str] = mapped_column(String(40), default="")
    maker: Mapped[str] = mapped_column(String(120), default="")
    mrp: Mapped[int] = mapped_column(Integer, default=0)
    rx: Mapped[bool] = mapped_column(Boolean, default=False)
    schedule: Mapped[str] = mapped_column(String(8), default="")     # "", H, H1, X
    storage: Mapped[str] = mapped_column(String(120), default="")
    photos: Mapped[list | None] = mapped_column(JSON, nullable=True)  # [{id, side}]
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)
    updated: Mapped[int] = mapped_column(Integer, default=now)
    # What a family reads when they type this medicine: one or two plain sentences, no brand claims.
    about: Mapped[str] = mapped_column(String(300), default="")
    organ: Mapped[str] = mapped_column(String(40), default="")       # body-map part it acts on, e.g. "pancreas"
    test: Mapped[str] = mapped_column(String(40), default="")        # lab test code that follows it, e.g. "hba1c"
    refill_days: Mapped[int] = mapped_column(Integer, default=0)     # usual days one pack lasts; 0 = not a regular medicine
    cold: Mapped[bool] = mapped_column(Boolean, default=False)       # needs a cold-chain bag (2–8 °C)


class CatalogTest(Base):
    __tablename__ = "catalog_tests"
    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    values: Mapped[int] = mapped_column(Integer, default=1)
    sample: Mapped[str] = mapped_column(String(40), default="Blood")
    fasting: Mapped[bool] = mapped_column(Boolean, default=False)
    tat_hours: Mapped[int] = mapped_column(Integer, default=24)
    about: Mapped[str] = mapped_column(String(240), default="")
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)


class Package(Base):
    __tablename__ = "packages"
    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    who: Mapped[str] = mapped_column(String(240), default="")
    tests: Mapped[list] = mapped_column(JSON, default=list)
    color: Mapped[str] = mapped_column(String(20), default="blue")
    icon: Mapped[str] = mapped_column(String(20), default="heart")
    price: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=False)
    updated: Mapped[int] = mapped_column(Integer, default=now)


class AdminDevice(Base):
    __tablename__ = "admin_devices"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    admin_id: Mapped[int] = mapped_column(Integer, index=True)
    key: Mapped[str] = mapped_column(String(64), index=True)          # hash of a random cookie set on the device
    label: Mapped[str] = mapped_column(String(80), default="")
    first: Mapped[int] = mapped_column(Integer, default=now)
    last: Mapped[int] = mapped_column(Integer, default=now)
    trusted: Mapped[bool] = mapped_column(Boolean, default=False)


class AccessGrant(Base):
    """Support asks a family for one-time access to their records; the family decides in their app."""
    __tablename__ = "access_grants"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("ag"))
    household_id: Mapped[str] = mapped_column(String(32), index=True)
    admin_email: Mapped[str] = mapped_column(String(120), default="")
    reason: Mapped[str] = mapped_column(String(300), default="")
    status: Mapped[str] = mapped_column(String(12), default="asked")   # asked | granted | declined | expired
    expires: Mapped[int] = mapped_column(Integer, default=0)
    created: Mapped[int] = mapped_column(Integer, default=now)


class DataRequest(Base):
    __tablename__ = "data_requests"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("dr"))
    household_id: Mapped[str] = mapped_column(String(32), index=True)
    user_id: Mapped[str] = mapped_column(String(32), default="")
    kind: Mapped[str] = mapped_column(String(12))                       # delete | copy | correct
    detail: Mapped[str] = mapped_column(String(400), default="")
    via: Mapped[str] = mapped_column(String(20), default="app")         # app | email | grievance
    status: Mapped[str] = mapped_column(String(12), default="open", index=True)
    due: Mapped[int] = mapped_column(Integer, default=0)
    done_note: Mapped[str] = mapped_column(String(300), default="")
    done_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created: Mapped[int] = mapped_column(Integer, default=now)


class Company(Base):
    __tablename__ = "companies"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("co"))
    name: Mapped[str] = mapped_column(String(120))
    code: Mapped[str] = mapped_column(String(16), unique=True, index=True)
    hr_email: Mapped[str] = mapped_column(String(160), default="")
    plan: Mapped[str] = mapped_column(String(160), default="")
    invited: Mapped[int] = mapped_column(Integer, default=0)
    price: Mapped[int] = mapped_column(Integer, default=0)              # per employee, INR
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created: Mapped[int] = mapped_column(Integer, default=now)


class CompanyMember(Base):
    __tablename__ = "company_members"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[str] = mapped_column(String(32), index=True)
    household_id: Mapped[str] = mapped_column(String(32), index=True)
    user_id: Mapped[str] = mapped_column(String(32), default="", index=True)
    joined: Mapped[int] = mapped_column(Integer, default=now)


class Offer(Base):
    __tablename__ = "offers"
    code: Mapped[str] = mapped_column(String(24), primary_key=True)
    title: Mapped[str] = mapped_column(String(160))
    applies: Mapped[str] = mapped_column(String(16), default="lab")     # lab | package | visit — never prescription medicines
    pct: Mapped[int] = mapped_column(Integer, default=0)
    flat: Mapped[int] = mapped_column(Integer, default=0)
    max_off: Mapped[int] = mapped_column(Integer, default=0)
    budget: Mapped[int] = mapped_column(Integer, default=0)
    spent: Mapped[int] = mapped_column(Integer, default=0)
    uses: Mapped[int] = mapped_column(Integer, default=0)
    once: Mapped[bool] = mapped_column(Boolean, default=True)
    ends: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created: Mapped[int] = mapped_column(Integer, default=now)


class OfferUse(Base):
    __tablename__ = "offer_uses"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(24), index=True)
    household_id: Mapped[str] = mapped_column(String(32), index=True)
    order_id: Mapped[str] = mapped_column(String(32), default="")
    amount: Mapped[int] = mapped_column(Integer, default=0)
    t: Mapped[int] = mapped_column(Integer, default=now)


class SavedAddress(Base):
    """A family's saved place: where the technician comes, or where medicines are delivered."""
    __tablename__ = "saved_addresses"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("ad"))
    household_id: Mapped[str] = mapped_column(String(32), index=True)
    label: Mapped[str] = mapped_column(String(20), default="Home")
    line1: Mapped[str] = mapped_column(String(120), default="")      # flat / house no. and floor
    line2: Mapped[str] = mapped_column(String(160), default="")      # building, street
    landmark: Mapped[str] = mapped_column(String(120), default="")
    area: Mapped[str] = mapped_column(String(80), default="")
    city: Mapped[str] = mapped_column(String(80), default="")
    state: Mapped[str] = mapped_column(String(40), default="")
    pin: Mapped[str] = mapped_column(String(6), default="", index=True)
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    acc: Mapped[int] = mapped_column(Integer, default=0)
    name: Mapped[str] = mapped_column(String(80), default="")
    phone: Mapped[str] = mapped_column(String(20), default="")
    note: Mapped[str] = mapped_column(String(160), default="")
    created: Mapped[int] = mapped_column(Integer, default=now)
    updated: Mapped[int] = mapped_column(Integer, default=now)


class AreaWait(Base):
    """"Tell me when you come here": families waiting for a partner in their PIN code."""
    __tablename__ = "area_waits"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    pin: Mapped[str] = mapped_column(String(6), index=True)
    kind: Mapped[str] = mapped_column(String(12), default="lab")
    household_id: Mapped[str] = mapped_column(String(32), index=True)
    created: Mapped[int] = mapped_column(Integer, default=now)
    notified: Mapped[int] = mapped_column(Integer, default=0)


class SchemeCard(Base):
    """A government health-cover card a family keeps in the app (PM-JAY, Aarogyasri, CGHS…). The number is encrypted;
    only the last four digits are shown in lists."""
    __tablename__ = "scheme_cards"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid.uuid4().hex)
    household_id: Mapped[str] = mapped_column(String(32), index=True)
    member_id: Mapped[str] = mapped_column(String(32), default="")
    scheme: Mapped[str] = mapped_column(String(24))
    blob: Mapped[str] = mapped_column(Text, default="")
    last4: Mapped[str] = mapped_column(String(4), default="")
    valid_until: Mapped[str] = mapped_column(String(10), default="")
    insurer: Mapped[str] = mapped_column(EncText("scheme_cards.insurer"), default="")       # private / employer cover: "Star Health"
    plan: Mapped[str] = mapped_column(EncText("scheme_cards.plan"), default="")          # "Family Floater"
    sum_insured: Mapped[int] = mapped_column(Integer, default=0)
    helpline: Mapped[str] = mapped_column(String(20), default="")
    helpline2: Mapped[str] = mapped_column(String(20), default="")   # a second line (customer care beside the TPA)
    members: Mapped[list | None] = mapped_column(JSON, nullable=True)  # person ids covered
    files: Mapped[dict | None] = mapped_column(JSON, nullable=True)    # {front, back, doc} → stored file ids (encrypted)
    terms: Mapped[dict | None] = mapped_column(EncJSON("scheme_cards.terms"), nullable=True)    # read from the policy PDF or typed: room rent, co-pay, waiting…
    claims: Mapped[list | None] = mapped_column(EncJSON("scheme_cards.claims"), nullable=True)   # [{id, person, hospital, amount, approved, date, kind, status, t}]
    created: Mapped[int] = mapped_column(Integer, default=now)


class MyDoctor(Base):
    """A doctor the family added themselves: name, speciality, where they sit, how to reach them."""
    __tablename__ = "my_doctors"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid.uuid4().hex)
    household_id: Mapped[str] = mapped_column(String(32), index=True)
    member_id: Mapped[str] = mapped_column(String(32), default="")
    name: Mapped[str] = mapped_column(EncText("my_doctors.name"))
    specialty: Mapped[str] = mapped_column(String(80), default="")
    hospital: Mapped[str] = mapped_column(String(120), default="")
    phone: Mapped[str] = mapped_column(String(20), default="")
    reg_no: Mapped[str] = mapped_column(String(40), default="")
    note: Mapped[str] = mapped_column(EncText("my_doctors.note"), default="")
    created: Mapped[int] = mapped_column(Integer, default=now)


class UploadLink(Base):
    """A link a person makes so a lab or hospital that is not on Urban Health can upload a report for them.
    Only the hash of the token is stored for lookup; the token itself is kept encrypted so the owner can share it again.
    Files that arrive are held as kind 'upload' (no access level can read them) until the owner accepts them."""
    __tablename__ = "upload_links"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("ul"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    token_enc: Mapped[bytes] = mapped_column(LargeBinary, default=b"")
    person_id: Mapped[str] = mapped_column(String(32), index=True)
    household_id: Mapped[str] = mapped_column(String(32), index=True)
    by_user: Mapped[str] = mapped_column(String(32), default="")
    code: Mapped[str] = mapped_column(String(8), default="")         # spoken at the counter; empty = not asked
    tries: Mapped[int] = mapped_column(Integer, default=0)          # wrong codes; the link locks at 5
    max_files: Mapped[int] = mapped_column(Integer, default=3)
    used: Mapped[int] = mapped_column(Integer, default=0)
    expires: Mapped[int] = mapped_column(Integer)
    revoked: Mapped[int] = mapped_column(Integer, default=0)
    created: Mapped[int] = mapped_column(Integer, default=now)



# ---------------------------------------------------------------------------------------------------------
# The shop desk (r178): a medical shop runs its whole counter here, not only the orders that came from the app.
# Stock is kept per batch, because expiry, recalls and the H1 register are all about the batch, never the brand.

class StockBatch(Base):
    """One batch of one medicine on a shop's shelf. Sales take from the batch that expires first."""
    __tablename__ = "stock_batches"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[str] = mapped_column(String(32), index=True)
    sku: Mapped[str] = mapped_column(String(40), index=True)
    name: Mapped[str] = mapped_column(String(120))
    batch: Mapped[str] = mapped_column(String(40), default="")
    exp: Mapped[str] = mapped_column(String(7), default="")          # YYYY-MM, as printed on the strip
    qty: Mapped[int] = mapped_column(Integer, default=0)             # strips / packs on the shelf now
    mrp: Mapped[float] = mapped_column(Float, default=0)             # per strip, GST included
    cost: Mapped[float] = mapped_column(Float, default=0)            # what the shop paid per strip, before GST
    gst: Mapped[float] = mapped_column(Float, default=5)             # GST rate on this medicine, %
    supplier_id: Mapped[str] = mapped_column(String(32), default="")
    purchase_id: Mapped[str] = mapped_column(String(32), default="")
    returned: Mapped[int] = mapped_column(Integer, default=0)        # strips sent back to the supplier
    created: Mapped[int] = mapped_column(Integer, default=now)


class StockLevel(Base):
    """The shop's own reorder level for a medicine. Kept apart from batches, which come and go."""
    __tablename__ = "stock_levels"
    store_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    sku: Mapped[str] = mapped_column(String(40), primary_key=True)
    reorder: Mapped[int] = mapped_column(Integer, default=0)
    supplier_id: Mapped[str] = mapped_column(String(32), default="")


class Supplier(Base):
    __tablename__ = "suppliers"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("sp"))
    store_id: Mapped[str] = mapped_column(String(32), index=True)
    name: Mapped[str] = mapped_column(String(120))
    gstin: Mapped[str] = mapped_column(String(20), default="")
    phone: Mapped[str] = mapped_column(String(20), default="")
    return_days: Mapped[int] = mapped_column(Integer, default=0)     # how long before expiry they take strips back
    created: Mapped[int] = mapped_column(Integer, default=now)


class Purchase(Base):
    """A supplier invoice, entered by hand or read from its photo, then checked by a person before it adds stock."""
    __tablename__ = "purchases"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("pr"))
    store_id: Mapped[str] = mapped_column(String(32), index=True)
    supplier_id: Mapped[str] = mapped_column(String(32), index=True)
    invoice_no: Mapped[str] = mapped_column(String(40), default="")
    date: Mapped[str] = mapped_column(String(10), default="")
    due: Mapped[str] = mapped_column(String(10), default="")
    lines: Mapped[list] = mapped_column(JSON, default=list)          # [{sku,name,batch,exp,qty,free,rate,mrp,gst}]
    taxable: Mapped[float] = mapped_column(Float, default=0)
    tax: Mapped[float] = mapped_column(Float, default=0)
    total: Mapped[float] = mapped_column(Float, default=0)
    paid: Mapped[float] = mapped_column(Float, default=0)
    status: Mapped[str] = mapped_column(String(12), default="draft")  # draft | added
    photo: Mapped[str] = mapped_column(String(64), default="")
    by: Mapped[str] = mapped_column(String(32), default="")
    t: Mapped[int] = mapped_column(Integer, default=now, index=True)


class CounterBill(Base):
    """A sale at the counter. offline_id makes a bill sent twice (after a dropped connection) count once."""
    __tablename__ = "counter_bills"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("cb"))
    store_id: Mapped[str] = mapped_column(String(32), index=True)
    no: Mapped[int] = mapped_column(Integer, default=0)
    offline_id: Mapped[str] = mapped_column(String(40), default="", index=True)
    lines: Mapped[list] = mapped_column(JSON, default=list)          # [{sku,name,qty,mrp,gst,batches:[{id,batch,exp,qty}],schedule}]
    mrp_total: Mapped[float] = mapped_column(Float, default=0)
    discount: Mapped[float] = mapped_column(Float, default=0)
    total: Mapped[int] = mapped_column(Integer, default=0)           # rounded, what was collected
    tax: Mapped[float] = mapped_column(Float, default=0)
    taxable: Mapped[float] = mapped_column(Float, default=0)
    pay: Mapped[str] = mapped_column(String(8), default="cash")      # cash | upi | card
    phone: Mapped[str] = mapped_column(EncText("counter_bills.phone"), default="")
    phone_ix: Mapped[str] = mapped_column(String(40), default="", index=True)   # blind index (api/fieldcrypt.blind)
    household_id: Mapped[str] = mapped_column(String(32), default="")
    rx: Mapped[dict | None] = mapped_column(JSON, nullable=True)     # {seen, patient, address, doctor, reg, file}
    by: Mapped[str] = mapped_column(String(32), default="")
    cancelled: Mapped[bool] = mapped_column(Boolean, default=False)
    t: Mapped[int] = mapped_column(Integer, default=now, index=True)


# --- the lab desk (r178): walk-ins, results with the lab's own ranges, critical values, quality control ---------------
class LabRange(Base):
    """A lab's own reference range and critical limits for one analyte. Labs print their own ranges; ours are only
    starting values until the lab saves its kit's."""
    __tablename__ = "lab_ranges"
    store_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    analyte: Mapped[str] = mapped_column(String(20), primary_key=True)
    lo: Mapped[float | None] = mapped_column(Float, nullable=True)
    hi: Mapped[float | None] = mapped_column(Float, nullable=True)
    lo_f: Mapped[float | None] = mapped_column(Float, nullable=True)     # women, where different
    hi_f: Mapped[float | None] = mapped_column(Float, nullable=True)
    crit_lo: Mapped[float | None] = mapped_column(Float, nullable=True)
    crit_hi: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit: Mapped[str] = mapped_column(String(20), default="")
    t: Mapped[int] = mapped_column(Integer, default=now)


class LabVisit(Base):
    """One patient's samples at a lab: a walk-in at the desk, or an app booking brought in by a technician."""
    __tablename__ = "lab_visits"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("lv"))
    store_id: Mapped[str] = mapped_column(String(32), index=True)
    no: Mapped[str] = mapped_column(String(24), index=True)
    order_id: Mapped[str] = mapped_column(String(32), default="", index=True)
    patient: Mapped[dict] = mapped_column(EncJSON("lab_visits.patient"), default=dict)        # {name, age, sex, phone}
    phone: Mapped[str] = mapped_column(EncText("lab_visits.phone"), default="")
    phone_ix: Mapped[str] = mapped_column(String(40), default="", index=True)   # blind index (api/fieldcrypt.blind)
    referred: Mapped[str] = mapped_column(EncText("lab_visits.referred"), default="")
    tests: Mapped[list] = mapped_column(JSON, default=list)          # [{code,name,price,tube}]
    total: Mapped[int] = mapped_column(Integer, default=0)
    pay: Mapped[str] = mapped_column(String(10), default="cash")
    send_app: Mapped[bool] = mapped_column(Boolean, default=False)
    household_id: Mapped[str] = mapped_column(String(32), default="")
    status: Mapped[str] = mapped_column(String(12), default="registered", index=True)  # registered|collected|resulted|signed
    results: Mapped[dict | None] = mapped_column(EncJSON("lab_visits.results"), nullable=True)   # {analyte: {v, flag, crit, held}}
    checks: Mapped[dict | None] = mapped_column(JSON, nullable=True)    # {sample: t, rerun: {analyte: v}, called: {t, by, note}}
    signed_by: Mapped[str] = mapped_column(String(32), default="")
    signed_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    by: Mapped[str] = mapped_column(String(32), default="")
    pq_sig: Mapped[dict | None] = mapped_column(JSON, nullable=True)    # Ed25519 + ML-DSA-65 over the signed content (api/pqc.py)
    collected_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    t: Mapped[int] = mapped_column(Integer, default=now, index=True)


class ReportLink(Base):
    """A signed lab report shared with a patient who may not have the app: a link the lab sends with its PDF.
    The page opens only with the last four digits of the patient's phone, locks after five wrong tries and ends by itself.
    Only the hash of the code is used for lookup; the code is kept encrypted so the lab can copy the link again.
    The report shown is a copy made at signing (encrypted), so the page never changes after the pathologist signs."""
    __tablename__ = "report_links"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("rl"))
    code_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    code_enc: Mapped[bytes] = mapped_column(LargeBinary, default=b"")
    store_id: Mapped[str] = mapped_column(String(32), index=True)
    visit_id: Mapped[str] = mapped_column(String(32), default="", index=True)
    last4: Mapped[str] = mapped_column(String(4), default="")
    blob: Mapped[bytes] = mapped_column(LargeBinary)                  # AES-GCM: {lab, patient, date, no, rows, signer}
    file_id: Mapped[str] = mapped_column(String(40), default="")      # an uploaded signed PDF (labs with their own software)
    tries: Mapped[int] = mapped_column(Integer, default=0)
    opens: Mapped[int] = mapped_column(Integer, default=0)
    opened_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    saved_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    saved_household: Mapped[str] = mapped_column(String(32), default="")
    recheck_day: Mapped[str] = mapped_column(String(10), default="")   # the date the family chose to repeat a test from this report; the lab sees a count only
    expires: Mapped[int] = mapped_column(Integer)
    revoked: Mapped[int] = mapped_column(Integer, default=0)
    created: Mapped[int] = mapped_column(Integer, default=now, index=True)


class LabQCTarget(Base):
    __tablename__ = "lab_qc_targets"
    store_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    analyte: Mapped[str] = mapped_column(String(20), primary_key=True)
    level: Mapped[int] = mapped_column(Integer, primary_key=True)
    mean: Mapped[float] = mapped_column(Float)
    sd: Mapped[float] = mapped_column(Float)
    lot: Mapped[str] = mapped_column(String(40), default="")
    lot_from: Mapped[str] = mapped_column(String(10), default="")     # YYYY-MM-DD the reagent lot changed


class LabQC(Base):
    __tablename__ = "lab_qc"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[str] = mapped_column(String(32), index=True)
    analyte: Mapped[str] = mapped_column(String(20), index=True)
    level: Mapped[int] = mapped_column(Integer, default=1)
    value: Mapped[float] = mapped_column(Float)
    rule: Mapped[str] = mapped_column(String(12), default="")         # "" pass | 1-2s warn | 1-3s / 2-2s / R-4s / 4-1s / 10x reject
    action: Mapped[str] = mapped_column(String(240), default="")
    by: Mapped[str] = mapped_column(String(32), default="")
    t: Mapped[int] = mapped_column(Integer, default=now, index=True)


class LabDevice(Base):
    __tablename__ = "lab_devices"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("ld"))
    store_id: Mapped[str] = mapped_column(String(32), index=True)
    name: Mapped[str] = mapped_column(String(80))
    model: Mapped[str] = mapped_column(String(80), default="")
    analytes: Mapped[list] = mapped_column(JSON, default=list)
    offline_since: Mapped[int | None] = mapped_column(Integer, nullable=True)
    t: Mapped[int] = mapped_column(Integer, default=now)


# --- the clinic desk (r178): follow-ups that come back, cashless claim papers ---------------------------------------------
class ClinicFollow(Base):
    """A patient the doctor wants to see again by a date. Made when the prescription is signed with a next visit,
    or by the desk. Booked is worked out from the queue and appointments, never typed in."""
    __tablename__ = "clinic_follows"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("cf"))
    store_id: Mapped[str] = mapped_column(String(32), index=True)
    doctor_id: Mapped[str] = mapped_column(String(32), default="")
    name: Mapped[str] = mapped_column(String(80))
    phone: Mapped[str] = mapped_column(String(20), default="")
    household_id: Mapped[str] = mapped_column(String(32), default="")
    member_id: Mapped[str] = mapped_column(String(32), default="")
    reason: Mapped[str] = mapped_column(String(160), default="")
    due: Mapped[str] = mapped_column(String(10), index=True)          # YYYY-MM-DD
    token_id: Mapped[str] = mapped_column(String(32), default="")    # the visit that asked for it
    reminded_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reminded_by: Mapped[str] = mapped_column(String(12), default="")  # whatsapp | app | desk
    closed: Mapped[str] = mapped_column(String(12), default="")       # "" | done | cancelled
    t: Mapped[int] = mapped_column(Integer, default=now)


class ClaimFile(Base):
    """The papers a cashless insurance claim needs, and which ones the clinic already has."""
    __tablename__ = "claim_files"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("cl"))
    store_id: Mapped[str] = mapped_column(String(32), index=True)
    name: Mapped[str] = mapped_column(EncText("claim_files.name"))
    phone: Mapped[str] = mapped_column(String(20), default="")
    household_id: Mapped[str] = mapped_column(String(32), default="")
    insurer: Mapped[str] = mapped_column(String(80), default="")
    what: Mapped[str] = mapped_column(EncText("claim_files.what"), default="")
    docs: Mapped[list] = mapped_column(EncJSON("claim_files.docs"), default=list)            # [{label, have}]
    status: Mapped[str] = mapped_column(String(12), default="papers")  # papers | sent | approved | denied
    t: Mapped[int] = mapped_column(Integer, default=now)


class CareAlert(Base):
    """A critical lab value on tests a doctor ordered, waiting for that doctor (carelink.py)."""

    __tablename__ = "care_alerts"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("ca"))
    store_id: Mapped[str] = mapped_column(String(32), index=True)        # the doctor's clinic
    doctor_id: Mapped[str] = mapped_column(String(32), index=True)
    token_id: Mapped[str] = mapped_column(String(32), index=True)        # the visit whose prescription asked for the tests
    household_id: Mapped[str] = mapped_column(String(32), default="")
    member: Mapped[str] = mapped_column(String(80), default="")
    lab_id: Mapped[str] = mapped_column(String(32), default="")
    visit_id: Mapped[str] = mapped_column(String(32), default="")
    kind: Mapped[str] = mapped_column(String(10), default="critical")   # critical | report (a normal report on tests the doctor asked for)
    values: Mapped[list] = mapped_column(JSON, default=list)
    note: Mapped[str] = mapped_column(String(240), default="")
    seen_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    escalated_at: Mapped[int | None] = mapped_column(Integer, nullable=True)   # desk told: doctor hadn't opened it in 15 min
    closed_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    t: Mapped[int] = mapped_column(Integer, default=now, index=True)


class StoreEvent(Base):
    """Who did what at a partner store, in plain words: bills, discounts, cancels, stock, orders, results (activity.py)."""

    __tablename__ = "store_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[str] = mapped_column(String(32), index=True)
    user_id: Mapped[str] = mapped_column(String(32), default="")
    who: Mapped[str] = mapped_column(String(80), default="")
    kind: Mapped[str] = mapped_column(String(16), default="")       # bill | discount | cancel | stock | purchase | order | lab | clinic | team | plan
    text: Mapped[str] = mapped_column(String(240), default="")
    ref: Mapped[str] = mapped_column(String(40), default="")
    amount: Mapped[float] = mapped_column(Float, default=0)
    t: Mapped[int] = mapped_column(Integer, default=now, index=True)


class AiSwitch(Base):
    """One AI off switch (api/aiswitch.py). No row means on: AI is switched OFF by a row with on=False.

    scope: platform (scope_id "")         — Urban Health admin, for everyone
           org      (scope_id store id)   — a hospital, lab or shop, for all its staff
           role     (scope_id "store:role") — one role inside that organisation (doctor, staff, owner…)
           person   (scope_id "u:<user id>" for a family member, "p:<partner user id>" for staff)
    feature: "*" for all AI, or one of aiswitch.FEATURES."""

    __tablename__ = "ai_switches"
    __table_args__ = (Index("ix_ai_switch_key", "scope", "scope_id", "feature", unique=True),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("ai"))
    scope: Mapped[str] = mapped_column(String(10))
    scope_id: Mapped[str] = mapped_column(String(80), default="")
    feature: Mapped[str] = mapped_column(String(20), default="*")
    on: Mapped[bool] = mapped_column(Boolean, default=True)
    by: Mapped[str] = mapped_column(String(160), default="")
    reason: Mapped[str] = mapped_column(String(300), default="")
    at: Mapped[int] = mapped_column(Integer, default=now)


class AiSwitchLog(Base):
    """Every change to an AI switch, signed with Ed25519 + ML-DSA-65 so the history cannot be quietly edited."""

    __tablename__ = "ai_switch_log"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("al"))
    scope: Mapped[str] = mapped_column(String(10), index=True)
    scope_id: Mapped[str] = mapped_column(String(80), default="", index=True)
    feature: Mapped[str] = mapped_column(String(20), default="*")
    on: Mapped[bool] = mapped_column(Boolean, default=True)
    by: Mapped[str] = mapped_column(String(160), default="")
    reason: Mapped[str] = mapped_column(String(300), default="")
    at: Mapped[int] = mapped_column(Integer, default=now, index=True)
    sig: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class StorePlan(Base):
    """A partner's software subscription (api/saas.py, 11 Dec 2026). One row per store; a store without a row is on Listed.

    plan:   listed (free, commission only) · daily (the software) · group (daily for several branches)
    status is worked out from the dates, not stored: trial while trial_until is ahead, active while paid_until is ahead,
    grace for a few days after that, then lapsed (Daily tools ask to renew; orders from the app keep coming)."""
    __tablename__ = "store_plans"
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id"), primary_key=True)
    plan: Mapped[str] = mapped_column(String(12), default="listed")
    period: Mapped[str] = mapped_column(String(8), default="month")        # month | year: what they last paid for
    branches: Mapped[int] = mapped_column(Integer, default=1)               # group: branches paid for, this one included
    trial_until: Mapped[int | None] = mapped_column(Integer, nullable=True)
    paid_until: Mapped[int | None] = mapped_column(Integer, nullable=True)
    commission_free_until: Mapped[int | None] = mapped_column(Integer, nullable=True)   # launch offer: 0% until then
    cancel_at_end: Mapped[bool] = mapped_column(Boolean, default=False)    # moves to Listed when the paid time ends
    source: Mapped[str] = mapped_column(String(16), default="")            # signup | admin | existing
    created: Mapped[int] = mapped_column(Integer, default=now)
    updated: Mapped[int] = mapped_column(Integer, default=now, onupdate=now)


class StoreInvoice(Base):
    """One payment for a partner's plan: a GST invoice the owner can download. Amounts in whole rupees."""
    __tablename__ = "store_invoices"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("si"))
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id"), index=True)
    number: Mapped[str] = mapped_column(String(24), default="", index=True)    # UHP-202612-00001, given when paid
    plan: Mapped[str] = mapped_column(String(12))
    period: Mapped[str] = mapped_column(String(8))                          # month | year
    branches: Mapped[int] = mapped_column(Integer, default=1)
    base: Mapped[int] = mapped_column(Integer, default=0)                   # before GST
    gst: Mapped[int] = mapped_column(Integer, default=0)
    total: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(10), default="pending")      # pending | paid | void
    provider: Mapped[str] = mapped_column(String(16), default="")           # razorpay | manual | demo
    ref: Mapped[str] = mapped_column(String(80), default="")                # payment id, UTR or note
    order_ref: Mapped[str] = mapped_column(String(64), default="", index=True)   # the Razorpay order this pays
    covers_from: Mapped[int | None] = mapped_column(Integer, nullable=True)
    covers_to: Mapped[int | None] = mapped_column(Integer, nullable=True)
    by: Mapped[str] = mapped_column(String(160), default="")
    t: Mapped[int] = mapped_column(Integer, default=now, index=True)
    paid_at: Mapped[int | None] = mapped_column(Integer, nullable=True)


class UserSetup(Base):
    """The guided first-time setup (family, first report, first medicine) for one account, so the app does not ask again
    on every phone. Done-ness is worked out from the records themselves; only skips, the dismissal and the celebration
    are kept here."""
    __tablename__ = "user_setup"
    user_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)     # {"skipped": [...], "dismissed": t, "celebrated": t, "started": t}
    updated: Mapped[int] = mapped_column(Integer, default=now)


from .fieldcrypt import _attach_accounts, _attach_blind  # noqa: E402
_attach_blind()
_attach_accounts()
