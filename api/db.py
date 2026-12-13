"""Database setup.

* DATABASE_URL set (Railway Postgres plugin)  -> PostgreSQL via psycopg 3
* otherwise                                   -> SQLite file next to the app (fine for demos; not shared between
                                                 Railway replicas and wiped on redeploy, so use Postgres in production)
"""
from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

ROOT = Path(__file__).resolve().parent.parent


def _url() -> str:
    u = os.getenv("DATABASE_URL", "").strip()
    if u:
        if u.startswith("postgres://"):
            u = "postgresql+psycopg://" + u[len("postgres://"):]
        elif u.startswith("postgresql://"):
            u = "postgresql+psycopg://" + u[len("postgresql://"):]
        return u
    for d in (ROOT / "data", Path("/tmp/dokko")):
        try:
            d.mkdir(parents=True, exist_ok=True)
            (d / ".w").write_text("ok")
            return f"sqlite:///{d / 'dokko.db'}"
        except OSError:
            continue
    return "sqlite:///:memory:"


DB_URL = _url()
IS_SQLITE = DB_URL.startswith("sqlite")
print(f"[db] backend={'sqlite (ephemeral!)' if IS_SQLITE else 'postgres'}", flush=True)
# Pool sizing matters more than it looks. FastAPI runs every `def` endpoint in AnyIO's threadpool, which is 40
# threads wide; SQLAlchemy's default pool is 5 + 10 overflow. The 25 requests that don't get a connection block
# inside SessionLocal() for pool_timeout (default 30s) and then raise. 35 connections covers the threadpool and
# the three daemon threads and still sits well under db-g1-small's max_connections. pool_timeout is short on
# purpose: failing in 10s frees the thread, where waiting 30s holds it and spreads the stall.
_POOL = {} if IS_SQLITE else {
    "pool_size": int(os.getenv("DB_POOL_SIZE", "6")),   # per worker; production sets 3+2 in deploy/gcp/env.yaml (db-f1-micro allows 25)
    "max_overflow": int(os.getenv("DB_POOL_OVERFLOW", "4")),
    "pool_timeout": int(os.getenv("DB_POOL_TIMEOUT", "10")),
    "pool_recycle": int(os.getenv("DB_POOL_RECYCLE", "1800")),   # the Cloud SQL proxy drops idle connections
}
engine = create_engine(
    DB_URL,
    pool_pre_ping=not IS_SQLITE,
    connect_args={"check_same_thread": False} if IS_SQLITE else {},
    future=True,
    **_POOL,
)
if IS_SQLITE:

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_conn, _):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        # wait for a lock instead of failing; the phone check and screenshots sign up while the app polls. The test
        # suite sets SQLITE_BUSY_MS low: there, the only wait is the rate limiter's own connection queuing behind the
        # request it is limiting, which can never succeed, and 8 seconds of it on every sign-up step was most of the
        # suite's hour (7 Dec 2026). Postgres in production is not affected.
        cur.execute(f"PRAGMA busy_timeout={int(os.getenv('SQLITE_BUSY_MS', '8000'))}")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, class_=Session)


class Base(DeclarativeBase):
    pass


@contextmanager
def session():
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


# Use as Depends(get_db, scope="function"): the save then happens before the reply is sent, so a save that fails
# answers with an error instead of a 200 that says it worked (found 25 Nov: a sign-up that answered 200 but was never saved).
def get_db():
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def ensure_columns() -> None:
    """create_all() only creates missing tables. New columns on old tables are added here, idempotently."""
    from sqlalchemy import inspect, text

    wanted_op = {"appointments": [("doctor_id", "VARCHAR(32) DEFAULT ''"), ("fee", "INTEGER DEFAULT 0"), ("pay", "VARCHAR(16) DEFAULT ''"), ("pay_ref", "VARCHAR(48) DEFAULT ''"),
                                  ("refund", "INTEGER DEFAULT 0"), ("held_until", "INTEGER DEFAULT 0"), ("pass_code", "VARCHAR(8) DEFAULT ''"), ("priority", "VARCHAR(12) DEFAULT ''"),
                                  ("checked_in", "INTEGER DEFAULT 0"), ("rating", "INTEGER"), ("rating_tags", "JSON"), ("rating_note", "VARCHAR(400) DEFAULT ''")],
                 "tokens": [("priority", "VARCHAR(12) DEFAULT ''"), ("priority_src", "VARCHAR(8) DEFAULT ''"), ("wa", "BOOLEAN DEFAULT FALSE")]}
    wanted = {"users": [("member_id", "VARCHAR(32)"), ("name_changed", "INTEGER"), ("role", "VARCHAR(12) DEFAULT 'member'"), ("aadhaar_verified", "INTEGER"), ("aadhaar_last4", "VARCHAR(4) DEFAULT ''"), ("aadhaar_dob", "VARCHAR(10) DEFAULT ''"), ("ref_code", "VARCHAR(12) DEFAULT ''"), ("referred_by", "VARCHAR(32) DEFAULT ''"), ("ref_rewarded", "INTEGER DEFAULT 0"), ("contact_changed", "INTEGER DEFAULT 0"), ("contact_changed_kind", "VARCHAR(8) DEFAULT ''"), ("lang", "VARCHAR(5) DEFAULT 'en'"), ("recovery_phone", "VARCHAR(20) DEFAULT ''")], "ai_jobs": [("tin", "INTEGER DEFAULT 0"), ("tout", "INTEGER DEFAULT 0")], "stores": [("gstin", "VARCHAR(20) DEFAULT ''"), ("gst_pct", "INTEGER DEFAULT 0"), ("commission_pct", "FLOAT"), ("board_token", "VARCHAR(32) DEFAULT ''"), ("landmark", "VARCHAR(160) DEFAULT ''"), ("profile", "JSON"), ("photos", "JSON"), ("pin_at", "INTEGER DEFAULT 0"), ("pin_by", "VARCHAR(80) DEFAULT ''"), ("pin_acc", "INTEGER DEFAULT 0"), ("step", "INTEGER DEFAULT 1"), ("host", "JSON"), ("seen_at", "INTEGER DEFAULT 0")], "admins": [("phone", "VARCHAR(20) DEFAULT ''"), ("fails", "INTEGER DEFAULT 0"), ("locked_until", "INTEGER DEFAULT 0"), ("session_epoch", "INTEGER DEFAULT 0"), ("summary", "BOOLEAN DEFAULT TRUE")], "blood_stock": [("batches", "JSON")], "scheme_cards": [("insurer", "VARCHAR(80) DEFAULT ''"), ("plan", "VARCHAR(80) DEFAULT ''"), ("sum_insured", "INTEGER DEFAULT 0"), ("helpline", "VARCHAR(20) DEFAULT ''"), ("members", "JSON"), ("files", "JSON"), ("terms", "JSON"), ("claims", "JSON"), ("helpline2", "VARCHAR(20) DEFAULT ''")], "orders": [("offered_at", "INTEGER"), ("tried", "JSON"), ("courier", "VARCHAR(16) DEFAULT ''"), ("pack", "JSON"), ("door_code", "VARCHAR(6) DEFAULT ''"), ("sample_id", "VARCHAR(40) DEFAULT ''"), ("cancel_fee", "INTEGER DEFAULT 0"), ("member_id", "VARCHAR(32)"), ("rx_files", "JSON"), ("addr", "JSON"), ("agent_id", "VARCHAR(32)"), ("accepted_at", "INTEGER"), ("started_at", "INTEGER"), ("arrived_at", "INTEGER"), ("done_at", "INTEGER"), ("visit_rating", "INTEGER"), ("visit_tags", "JSON"), ("visit_note", "VARCHAR(400) DEFAULT ''"), ("verified_by", "VARCHAR(32)"), ("verified_at", "INTEGER"), ("rx_doctor", "VARCHAR(120) DEFAULT ''"), ("rx_reg_no", "VARCHAR(40) DEFAULT ''"), ("rx_date", "VARCHAR(10) DEFAULT ''"), ("verify_note", "VARCHAR(400) DEFAULT ''")],
              "invites": [("role", "VARCHAR(12) DEFAULT 'member'")],
              "partner_users": [("invite_hash", "VARCHAR(64) DEFAULT ''"), ("invite_exp", "INTEGER DEFAULT 0"), ("fails", "INTEGER DEFAULT 0"), ("locked_until", "INTEGER DEFAULT 0"), ("session_epoch", "INTEGER DEFAULT 0"), ("last_device", "VARCHAR(80) DEFAULT ''"), ("reg_no", "VARCHAR(40) DEFAULT ''"), ("specialty", "VARCHAR(60) DEFAULT ''"), ("verified", "BOOLEAN DEFAULT FALSE"), ("rating", "FLOAT DEFAULT 0"), ("rating_n", "INTEGER DEFAULT 0")],
              "appointments": [("transcript", "JSON"), ("rx", "JSON"), ("summary", "TEXT DEFAULT ''"), ("call_started", "INTEGER"), ("call_ended", "INTEGER"), ("eye", "JSON")],
              "households": [("backup_at", "INTEGER"), ("backup_to", "VARCHAR(200) DEFAULT ''")],
              "notices": [("to_user", "VARCHAR(32) DEFAULT ''")],
              "household_invites": [("name", "VARCHAR(80) DEFAULT ''"), ("sent_at", "INTEGER DEFAULT 0"), ("sends", "INTEGER DEFAULT 1"), ("opened", "INTEGER DEFAULT 0"), ("person_id", "VARCHAR(32) DEFAULT ''"), ("rel_ok", "INTEGER DEFAULT 0")],
              "people": [("abha_hash", "VARCHAR(64) DEFAULT ''")],
              "donors": [("paused_until", "VARCHAR(10) DEFAULT ''"), ("radius_km", "INTEGER DEFAULT 15"), ("history", "JSON")],
              "catalog_meds": [("about", "VARCHAR(300) DEFAULT ''"), ("organ", "VARCHAR(40) DEFAULT ''"), ("test", "VARCHAR(40) DEFAULT ''"),
                               ("refill_days", "INTEGER DEFAULT 0"), ("cold", "BOOLEAN DEFAULT FALSE")]}
    # "admins" was listed twice in the literal above, so the first list (phone, fails, locks, epoch, summary) was being
    # dropped. Kept as one list now.
    wanted["tokens"] = [("vitals", "JSON"), ("paid", "VARCHAR(12) DEFAULT ''")] + wanted_op["tokens"]
    wanted["appointments"] += wanted_op["appointments"]
    wanted["lab_visits"] = [("pq_sig", "JSON")]
    wanted["users"] += [("email_ix", "VARCHAR(40)"), ("phone_ix", "VARCHAR(40)"), ("recovery_ix", "VARCHAR(40)")]   # sign-in lookup hashes
    wanted["partner_users"] += [("email_ix", "VARCHAR(40)"), ("phone_ix", "VARCHAR(40)")]
    wanted["admins"] += [("email_ix", "VARCHAR(40)"), ("phone_ix", "VARCHAR(40)")]
    wanted["stores"] += [("owner_ix", "VARCHAR(40)")]
    for _t in ("lab_visits", "tokens", "counter_bills"):                       # blind index for the encrypted phone
        wanted[_t] = wanted.get(_t, []) + [("phone_ix", "VARCHAR(40) DEFAULT ''")]                                   # post-quantum report signature (api/pqc.py)
    wanted["partner_users"] = wanted.get("partner_users", []) + [("pin_hash", "VARCHAR(200) DEFAULT ''"), ("pin_fails", "INTEGER DEFAULT 0"),
                                                                 ("pin_locked", "INTEGER DEFAULT 0"), ("staff_no", "VARCHAR(12) DEFAULT ''"),
                                                                 ("timings", "JSON")]
    wanted["admins"] += [("totp_secret", "VARCHAR(200) DEFAULT ''"), ("totp_step", "INTEGER DEFAULT 0")]
    wanted["users"] += [("totp_secret", "VARCHAR(200) DEFAULT ''"), ("totp_step", "INTEGER DEFAULT 0")]
    wanted["partner_users"] += [("totp_secret", "VARCHAR(200) DEFAULT ''"), ("totp_step", "INTEGER DEFAULT 0"), ("reg_doc", "VARCHAR(64) DEFAULT ''"),
                                ("reg_expiry", "VARCHAR(10) DEFAULT ''"), ("verify_by", "VARCHAR(120) DEFAULT ''"),
                                ("languages", "VARCHAR(80) DEFAULT ''"), ("fee", "INTEGER DEFAULT 0"), ("video_fee", "INTEGER DEFAULT 0")]
    insp = inspect(engine)
    with engine.begin() as conn:
        for table, cols in wanted.items():
            if table not in insp.get_table_names():
                continue
            have = {c["name"] for c in insp.get_columns(table)}
            for name, typ in cols:
                if name not in have:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {typ}"))
                    print(f"[db] added column {table}.{name}", flush=True)
                    if (table, name) == ("catalog_meds", "cold"):
                        # Insulin and vaccines travel in a cold bag; mark the ones already in the list once.
                        conn.execute(text("UPDATE catalog_meds SET cold = TRUE WHERE lower(name) LIKE '%insulin%' OR lower(salt) LIKE '%insulin%' OR lower(name) LIKE '%vaccin%'"))
        # Encrypted columns (api/fieldcrypt.py) hold ciphertext longer than the old VARCHAR(n) limits: widen them to
        # TEXT once. Widening never loses data and is instant on Postgres; SQLite has no length limits.
        if engine.dialect.name == "postgresql":
            from .fieldcrypt import COLUMNS
            for table, names in COLUMNS.items():
                if table not in insp.get_table_names():
                    continue
                types = {c["name"]: str(c["type"]).upper() for c in insp.get_columns(table)}
                for name in names:
                    if types.get(name, "").startswith("VARCHAR"):
                        conn.execute(text(f"ALTER TABLE {table} ALTER COLUMN {name} TYPE TEXT"))
                        print(f"[db] widened {table}.{name} to TEXT for encryption", flush=True)
        # The blind-index columns (api/fieldcrypt.BLIND) were added to existing tables above; give them their index.
        for table in ("lab_visits", "tokens", "counter_bills"):
            if table in insp.get_table_names():
                conn.execute(text(f"CREATE INDEX IF NOT EXISTS ix_{table}_phone_ix ON {table} (phone_ix)"))
        for table, cols in (("users", ("email_ix", "phone_ix", "recovery_ix")), ("partner_users", ("email_ix", "phone_ix")),
                            ("admins", ("email_ix", "phone_ix")), ("stores", ("owner_ix",))):
            if table in insp.get_table_names():
                for c in cols:
                    conn.execute(text(f"CREATE INDEX IF NOT EXISTS ix_{table}_{c} ON {table} ({c})"))
        # Sign-in finds accounts through these hashes, so every account has them before the first request is served.
        from .fieldcrypt import backfill_accounts
        n = backfill_accounts(conn)
        if n:
            print(f"[db] sign-in lookup hashes checked for {n} accounts", flush=True)


def ensure_indexes() -> None:
    """create_all() adds indexes only with the table. An index declared on a model that already exists in the
    database is never created, so new ones are issued here, idempotently. Safe to run on every boot."""
    from sqlalchemy import text

    want = [
        ("ix_reminders_sent_t", "reminders_sent", "(t)"),
        ("ix_phrases_pending", "phrases", "(done, tries, created)"),
        ("ix_task_locks_until", "task_locks", "(until)"),
        ("ix_rtc_relay_pick", "rtc_relay", "(aid, to_role, id)"),
        ("ix_track_pings_pick", "track_pings", "(order_id, id)"),
        ("ix_orders_agent_state", "orders", "(agent_id, status)"),
        ("ix_rate_hits_seen", "rate_hits", "(seen)"),
        ("ix_tokens_day", "tokens", "(store_id, doctor_id, day, number)"),
        ("ix_tokens_open", "tokens", "(store_id, day, state)"),
    ]
    with engine.begin() as c:
        for name, table, cols in want:
            try:
                c.execute(text(f"CREATE INDEX IF NOT EXISTS {name} ON {table} {cols}"))
            except Exception as e:   # a missing table on a fresh install, or a backend without IF NOT EXISTS
                print(f"[db] index {name}: {type(e).__name__}: {str(e)[:120]}", flush=True)
