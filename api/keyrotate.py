"""Key rotation for health data at rest (Urban Health, 13 Dec 2026).

Every record already gets its own fresh key when it is written (the hybrid X25519 + ML-KEM-768 envelope in
api/pqc.py, or a fresh AES-256-GCM nonce). What changes on a rotation is the *root* key those per-record keys
come from: DATA_KEY. A rotation is only safe if nothing is left that needs a key we are about to forget, so:

1. deploy/vm/rotate-data-key.sh copies the current DATA_KEY to DATA_KEY_PREV, makes a new random DATA_KEY in
   Secret Manager (the value never appears on a screen or in a log) and restarts the app. Reads try the new key
   first and then the previous one, so nothing is unreadable at any moment.
2. This module re-encrypts every sealed value still under an older key, in the background, in small batches
   (tick(), run by the task standby about every hour). Each new copy is decrypted again and compared with the
   original bytes before it replaces the old one.
3. The next rotation refuses to start until status() reports no value on an older key and none it could not
   identify. A value is never rewritten unless it was positively identified, so an unknown format is left
   exactly as it is and simply blocks the next rotation until someone looks at it.

Also turns old-format values (AES-GCM v1/f1) into the post-quantum envelope (q1) when PQC_AT_REST=1.
Records are rotated at least every 90 days (ROTATE_DAYS); the admin console shows the key's age.
"""
from __future__ import annotations

import os
import secrets
import time

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import LargeBinary, select

from .family import _key, keys, pqc_writes

ROTATE_DAYS = int(os.getenv("ROTATE_DAYS", "90"))
# (associated data, prefix of the classic format, may it move to the q1 envelope?)
# medid and the device link read only their classic v1 format, so they stay v1 (under the new key).
CONTEXTS = ((b"tht-state-v1", b"v1", True), (b"tht-file-v1", b"f1", True),
            (b"tht-medid-v1", b"v1", False), (b"tht-devlink-v1", b"v1", False))


def _aes_open(key: bytes, blob: bytes, aad: bytes) -> bytes:
    return AESGCM(key).decrypt(blob[2:14], blob[14:], aad)


def _pq_open(blob: bytes, aad: bytes, current_only: bool) -> bytes:
    from . import pqc
    if not current_only:
        return pqc.open_(blob, aad)
    from .pqc import AESGCM as _A, X25519PublicKey, CT_LEN, HEAD, N_LEN, X_LEN, MAGIC, _combine, current
    k = current()
    i = len(MAGIC)
    ct_x, ct_m, nonce, body = blob[i:i + X_LEN], blob[i + X_LEN:i + X_LEN + CT_LEN], blob[HEAD - N_LEN:HEAD], blob[HEAD:]
    ss_x = k.x.exchange(X25519PublicKey.from_public_bytes(ct_x))
    return _A(_combine(k.k.decapsulate(ct_m), ss_x, ct_x, k.xp)).decrypt(nonce, body, aad)


def classify(blob: bytes | None):
    """(context, plaintext, is_current) for a value we can positively identify, or None.

    is_current means: sealed under today's root key, and already in the format new writes use."""
    if not blob or len(blob) < 30:
        return None
    pref = bytes(blob[:2])
    for aad, classic, pq_ok in CONTEXTS:
        if pref == b"q1":
            if not pq_ok:
                continue
            try:
                return (aad, classic, pq_ok), _pq_open(blob, aad, True), True     # never downgrade q1
            except Exception:
                pass
            try:
                return (aad, classic, pq_ok), _pq_open(blob, aad, False), False
            except Exception:
                continue
        elif pref == classic:
            try:
                raw = _aes_open(_key(), blob, aad)
                return (aad, classic, pq_ok), raw, not (pq_ok and pqc_writes())
            except Exception:
                pass
            for k in keys()[1:]:
                try:
                    return (aad, classic, pq_ok), _aes_open(k, blob, aad), False
                except Exception:
                    continue
    return None


def rewrap(ctx, raw: bytes) -> bytes:
    """The same plaintext under today's root key, in the format new writes use. Verified before it is returned."""
    aad, classic, pq_ok = ctx
    if pq_ok and pqc_writes():
        from . import pqc
        out = pqc.seal(raw, aad)
        assert _pq_open(out, aad, True) == raw
    else:
        nonce = secrets.token_bytes(12)
        out = classic + nonce + AESGCM(_key()).encrypt(nonce, raw, aad)
        assert _aes_open(_key(), out, aad) == raw
    return out


SEALED_COLUMNS = ("blob", "token_enc", "code_enc")


def _columns():
    """Every mapped binary column that holds a sealed value: (model, column name)."""
    from .db import Base
    for m in Base.registry.mappers:
        cls = m.class_
        for name in SEALED_COLUMNS:
            col = getattr(cls.__table__.c, name, None)
            if col is not None and isinstance(col.type, LargeBinary):
                yield cls, name


def scan(db, fix: bool, limit: int = 400) -> dict:
    """Go through sealed values; with fix, re-encrypt up to `limit` that are on an older key or format."""
    st = {"checked": 0, "current": 0, "old": 0, "unknown": 0, "fixed": 0, "tables": {}}
    budget = limit
    for cls, name in _columns():
        col = getattr(cls, name)
        where = f"{cls.__tablename__}.{name}"
        for row in db.scalars(select(cls).where(col.is_not(None))).all():
            val = getattr(row, name)
            if not val:                       # empty default (b""): nothing sealed here
                continue
            st["checked"] += 1
            c = classify(val)
            if c is None:
                st["unknown"] += 1
                st["tables"][where] = st["tables"].get(where, 0) + 1
                continue
            ctx, raw, cur = c
            if cur:
                st["current"] += 1
                continue
            st["old"] += 1
            if fix and budget > 0:
                setattr(row, name, rewrap(ctx, raw))
                budget -= 1
                st["fixed"] += 1
                if st["fixed"] % 100 == 0:
                    db.commit()             # short transactions: never hold locks for a whole pass
        if fix:
            db.flush()
    f = _fields(db, fix, budget)
    budget = f.pop("_budget")
    st.update(f)
    st.update(_bucket(db, fix, budget))
    st["old"] -= st["fixed"]
    return st


def _fields(db, fix: bool, budget: int) -> dict:
    """Encrypted text/JSON columns (api/fieldcrypt.py): plaintext written before field encryption, or values under an
    older key, are re-saved through the column type, which seals them under today's key."""
    from sqlalchemy import JSON as _J, Text as _T, type_coerce, update
    from .db import Base
    from .fieldcrypt import COLUMNS, PREFIX, decrypt_str, is_current
    out = {"fieldChecked": 0, "fieldOld": 0, "fieldFixed": 0, "fieldUnknown": 0}
    tables = {t.name: t for t in Base.metadata.sorted_tables}
    for tname, names in COLUMNS.items():
        t = tables.get(tname)
        if t is None:
            continue
        pk = list(t.primary_key.columns)
        for name in names:
            col = t.c[name]
            raw_t = _J() if col.type.impl.__class__.__name__ == "JSON" else _T()
            rows = db.execute(select(*pk, type_coerce(col, raw_t).label("v")).where(col.is_not(None))).all()
            for row in rows:
                v = row.v
                if v in (None, "", [], {}):
                    continue
                out["fieldChecked"] += 1
                column = f"{tname}.{name}"
                if isinstance(v, str) and v.startswith(PREFIX):
                    if is_current(v, column):
                        continue
                    try:
                        plain = decrypt_str(v, column)
                    except Exception:
                        plain = None
                    if plain is None:
                        if isinstance(raw_t, _T):          # plain text that merely starts with "e1:"
                            plain = v
                        else:
                            out["fieldUnknown"] += 1
                            continue
                    value = __import__("json").loads(plain) if isinstance(raw_t, _J) and plain is not v else plain
                else:
                    value = v                               # plaintext from before field encryption
                out["fieldOld"] += 1
                if fix and budget > 0:
                    db.execute(update(t).where(*[c == getattr(row, c.name) for c in pk]).values({name: value}))
                    budget -= 1
                    out["fieldFixed"] += 1
                    if out["fieldFixed"] % 100 == 0:
                        db.commit()         # short transactions: never hold locks for a whole pass
    out["fieldOld"] -= out["fieldFixed"]
    out["_budget"] = budget
    return out


def _bucket(db, fix: bool, budget: int) -> dict:
    """Files kept in the bucket (S3/GCS) are sealed the same way; their rows only point at them."""
    from . import storage
    from .models import StoredFile
    s3 = storage._s3()
    out = {"bucketChecked": 0, "bucketOld": 0, "bucketUnknown": 0, "bucketFixed": 0}
    if not s3:
        return out
    bucket = os.getenv("S3_BUCKET")
    for row in db.scalars(select(StoredFile).where(StoredFile.where == "s3")).all():
        key = f"{storage.PREFIX}{row.household_id}/{row.file_id}"
        try:
            blob = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
        except Exception:
            out["bucketUnknown"] += 1
            continue
        out["bucketChecked"] += 1
        c = classify(blob)
        if c is None:
            out["bucketUnknown"] += 1
            continue
        ctx, raw, cur = c
        if cur:
            continue
        if fix and budget > 0:
            s3.put_object(Bucket=bucket, Key=key, Body=rewrap(ctx, raw), ContentType="application/octet-stream")
            budget -= 1
            out["bucketFixed"] += 1
        else:
            out["bucketOld"] += 1
    return out


def key_age_days(db) -> int:
    """Days since today's root key was first seen by this app (recorded the first time each key id appears)."""
    import hashlib
    from .models import Setting
    kid = "datakey:" + hashlib.sha256(b"kid|" + _key()).hexdigest()[:16]
    row = db.get(Setting, kid)
    if row is None:
        row = Setting(key=kid, value={"since": int(time.time())})
        db.add(row)
        db.flush()
    return max(0, int((time.time() - int((row.value or {}).get("since", time.time()))) // 86400))


def status(db) -> dict:
    st = scan(db, fix=False)
    age = key_age_days(db)
    clean = (st["old"] == 0 and st["unknown"] == 0 and st["bucketOld"] == 0 and st["bucketUnknown"] == 0
             and st["fieldOld"] == 0 and st["fieldUnknown"] == 0)
    return {**st, "keyAgeDays": age, "rotateEveryDays": ROTATE_DAYS, "rotationDue": age >= ROTATE_DAYS,
            "readyToRotate": clean, "postQuantumWrites": pqc_writes(),
            "previousKeyLoaded": bool(os.getenv("DATA_KEY_PREV", "").strip())}


def tick(limit: int = 3000) -> dict:
    from .models import now
    from .db import session
    with session() as db:
        st = scan(db, fix=True, limit=limit)
        key_age_days(db)
        from sqlalchemy import delete as _del
        from .models import OtpCode, now
        db.execute(_del(OtpCode).where(OtpCode.created < now() - 86400))   # spent sign-in codes (and old plain targets) go after a day
        db.commit()
        from .fieldcrypt import backfill_blind
        st["blindFilled"] = backfill_blind(db, limit)
    return {k: st[k] for k in ("checked", "fixed", "old", "unknown", "fieldFixed", "fieldOld", "fieldUnknown",
                               "bucketFixed", "bucketOld", "bucketUnknown", "blindFilled")}


# ---- admin: Security → Encryption keys (owner only) ------------------------------------------------------------------
from fastapi import APIRouter, Depends  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from .admin import owner  # noqa: E402
from .db import get_db  # noqa: E402

r = APIRouter(prefix="/api/admin/security")


@r.get("/keys")
def keys_status(a=Depends(owner), db: Session = Depends(get_db, scope="function")):
    """Key age, whether a rotation is due, and how many sealed values are still on an older key. No key material."""
    return status(db)


if __name__ == "__main__":              # python -m api.keyrotate status   (used by rotate-data-key.sh)
    import json
    import sys
    from .db import session
    with session() as db:
        out = status(db) if (sys.argv[1:] or ["status"])[0] == "status" else scan(db, fix=True, limit=10**9)
    print(json.dumps(out))
