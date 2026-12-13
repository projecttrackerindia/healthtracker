"""Field-level encryption for personal and health columns (Urban Health, 13 Dec 2026).

Records and files were already sealed (api/family.py, api/pqc.py), but names, visit reasons, prescriptions,
chat messages, order items, lab results and notification text sat in ordinary database columns, protected only
by the cloud disk encryption. These columns now hold AES-256-GCM ciphertext:

    e1:<base64url(nonce || ciphertext+tag)>

* The key is derived from DATA_KEY (the same root as everything else at rest, so one rotation covers it), with
  a separate derivation so a field key can never decrypt a record and the reverse.
* The associated data is the column's own name ("orders.items"), so a value copied into another column or
  another table will not decrypt.
* AES-256 keeps about 128-bit strength against a quantum computer (Grover); there is no public-key step here
  for Shor's algorithm to break, so a post-quantum envelope would add 1 KB per field and no security.
* Reads accept plaintext written before this release, so nothing breaks while api/keyrotate.py encrypts the
  existing rows in the background. Empty strings stay empty (they say nothing); None stays NULL.
* These columns can no longer be searched or sorted inside the database. Code that compared them in SQL now
  compares after reading (see admin user search, the security-alert de-duplication, the repeat visit check).
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import JSON, Text
from sqlalchemy.types import TypeDecorator

PREFIX = "e1:"


def _fkey(root: bytes) -> bytes:
    return hashlib.sha256(b"urbanhealth-field-v1|" + root).digest()


def _current() -> bytes:
    from .family import _key
    return _fkey(_key())


def _all() -> list[bytes]:
    from .family import keys
    return [_fkey(k) for k in keys()]


def encrypt_str(value: str, column: str) -> str:
    nonce = secrets.token_bytes(12)
    ct = AESGCM(_current()).encrypt(nonce, value.encode("utf-8"), b"field|" + column.encode())
    return PREFIX + base64.urlsafe_b64encode(nonce + ct).decode().rstrip("=")


def _raw(token: str) -> bytes:
    b = token[len(PREFIX):]
    return base64.urlsafe_b64decode(b + "=" * (-len(b) % 4))


def decrypt_str(token: str, column: str) -> str:
    raw = _raw(token)
    last: Exception | None = None
    for k in _all():                       # today's key first, then the previous one during a rotation
        try:
            return AESGCM(k).decrypt(raw[:12], raw[12:], b"field|" + column.encode()).decode("utf-8")
        except Exception as e:
            last = e
    raise last or ValueError("cannot decrypt field")


def _looks_sealed(value: str) -> bool:
    """Shaped like our ciphertext (valid base64url, at least nonce + tag), unlike text that starts with "e1:"."""
    import re
    body = value[len(PREFIX):]
    return len(body) >= 38 and re.fullmatch(r"[A-Za-z0-9_-]+", body) is not None


_WARNED: set[str] = set()


def _unreadable(column: str) -> None:
    if column not in _WARNED:                # once per column: a missing key must be visible, never silent
        _WARNED.add(column)
        print(f"[fieldcrypt] a value in {column} cannot be decrypted with the loaded keys (is DATA_KEY_PREV missing?)", flush=True)


def _sealed(value, column: str) -> bool:
    """Really one of ours (decrypts), not text a person happened to start with "e1:"."""
    if not (isinstance(value, str) and value.startswith(PREFIX)):
        return False
    try:
        decrypt_str(value, column)
        return True
    except Exception:
        return False


def is_current(token: str, column: str) -> bool:
    """Sealed under today's key (False for plaintext or an older key)."""
    if not (isinstance(token, str) and token.startswith(PREFIX)):
        return False
    try:
        raw = _raw(token)
        AESGCM(_current()).decrypt(raw[:12], raw[12:], b"field|" + column.encode())
        return True
    except Exception:
        return False


from sqlalchemy.sql import operators as _ops


class _Guard(TypeDecorator.Comparator):
    """An encrypted column compared with a value in SQL never matches (each write has a fresh nonce), so a forgotten
    `User.email == x` would fail silently. Fail loudly instead; look rows up through the blind index (*_ix)."""
    _BAD = {_ops.eq, _ops.ne, _ops.like_op, _ops.ilike_op, _ops.notlike_op, _ops.notilike_op, _ops.in_op, _ops.not_in_op,
            _ops.startswith_op, _ops.endswith_op, _ops.contains_op}

    def operate(self, op, *other, **kw):
        if op in self._BAD and other and not (other[0] is None or other[0] == ""):
            raise TypeError("Encrypted column compared in SQL: use its blind index (api/fieldcrypt).")
        return super().operate(op, *other, **kw)


class EncText(TypeDecorator):
    """A text column stored encrypted. Python sees plain str; the database sees e1:… ciphertext."""

    impl = Text
    cache_ok = True
    comparator_factory = _Guard

    def __init__(self, column: str, *a, **kw):
        super().__init__(*a, **kw)
        self.column = column

    def process_bind_param(self, value, dialect):
        if value is None or value == "":
            return value
        if _sealed(value, self.column):
            return value                    # already sealed (re-saving a row as read raw): never double-wrap
        return encrypt_str(str(value), self.column)

    def process_result_value(self, value, dialect):
        if isinstance(value, str) and value.startswith(PREFIX):
            try:
                return decrypt_str(value, self.column)
            except Exception:
                if not _looks_sealed(value):
                    return value            # plaintext that merely starts with "e1:"
                _unreadable(self.column)
                return ""                   # never hand ciphertext to the app as if it were text
        return value                        # written before this release, or empty


class EncJSON(TypeDecorator):
    """A JSON column whose value is stored as one encrypted JSON string."""

    impl = JSON
    cache_ok = True

    def __init__(self, column: str, *a, **kw):
        super().__init__(*a, **kw)
        self.column = column

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if _sealed(value, self.column):
            return value
        return encrypt_str(json.dumps(value, separators=(",", ":"), ensure_ascii=False), self.column)

    def process_result_value(self, value, dialect):
        if isinstance(value, str) and value.startswith(PREFIX):
            try:
                return json.loads(decrypt_str(value, self.column))
            except Exception:
                _unreadable(self.column)
                return None                 # never hand ciphertext to code that expects a dict or a list
        return value


# The encrypted columns, table -> columns. db.py widens VARCHAR ones to TEXT on Postgres (ciphertext is longer);
# keyrotate.py encrypts old plaintext and moves values to a new key after a rotation.
COLUMNS = {
    "notices": ("title", "body"),
    "appointments": ("member_name", "why", "note", "summary", "rating_note", "transcript", "rx", "eye"),
    "messages": ("text", "sender_name"),
    "tokens": ("member", "why", "vitals", "phone"),
    "orders": ("address", "member", "addr", "items", "rating_note", "verify_note", "visit_note"),
    "lab_visits": ("patient", "results", "referred", "phone"),
    "people": ("name",),
    "users": ("name", "email", "phone", "recovery_phone"),
    "partner_users": ("email", "phone"),
    "admins": ("email", "phone"),
    "stores": ("owner_email",),
    "scheme_cards": ("insurer", "plan", "terms", "claims"),
    "claim_files": ("name", "what", "docs"),
    "counter_bills": ("phone",),
    "my_doctors": ("name", "note"),
}


# ---- blind index: find a row by phone without storing the phone readable (13 Dec 2026) ---------------------------------
# A patient's phone on desk records (lab visits, OP tokens, counter bills) is encrypted like any other field, and a keyed
# hash of its last ten digits sits beside it (<column>_ix) for lookups. The hash key comes from SECRET_KEY's derived
# root, which a DATA_KEY rotation does not change, so the index stays valid across planned data-key rotations.
BLIND = {"lab_visits": ("phone",), "tokens": ("phone",), "counter_bills": ("phone",)}


def _bkey() -> bytes:
    from .family import _legacy_key
    return hashlib.sha256(b"urbanhealth-blind-v1|" + _legacy_key()).digest()


def blind(value: str | None) -> str:
    """Keyed hash of a phone's last ten digits; "" for no number. Same input, same output, unreadable without the key."""
    import hmac
    d = "".join(c for c in (value or "") if c.isdigit())[-10:]
    return hmac.new(_bkey(), d.encode(), hashlib.sha256).hexdigest()[:40] if len(d) >= 6 else ""


def _attach_blind() -> None:
    """Keep <column>_ix in step with the phone on every insert and update, whoever writes the row."""
    from sqlalchemy import event
    from . import models
    for cls in (models.LabVisit, models.Token, models.CounterBill):
        def _set(mapper, conn, target):
            target.phone_ix = blind(target.phone)
        event.listen(cls, "before_insert", _set)
        event.listen(cls, "before_update", _set)


def backfill_blind(db, limit: int = 2000) -> int:
    """Rows written before the blind index existed: fill <column>_ix from the (decrypted) phone, a batch at a time."""
    from sqlalchemy import or_, select, update
    from . import models
    n = 0
    for cls in (models.LabVisit, models.Token, models.CounterBill):
        rows = db.execute(select(cls.id, cls.phone).where(or_(cls.phone_ix == "", cls.phone_ix.is_(None)), cls.phone != "", cls.phone.is_not(None)).limit(limit)).all()
        for rid, ph in rows:
            ix = blind(ph)
            if ix:
                db.execute(update(cls).where(cls.id == rid).values(phone_ix=ix))
                n += 1
        if n:
            db.commit()
    return n


# ---- account sign-in contacts (13 Dec 2026) -------------------------------------------------------------------------
# A family account's email, mobile and recovery mobile, and a partner sign-in's email and mobile, are encrypted. Sign-in
# finds the account through these keyed hashes. None (not "") when there is no value, so many empty rows never collide.
def email_key(value: str | None) -> str | None:
    import hmac
    v = (value or "").strip().lower()
    return hmac.new(_bkey(), b"email|" + v.encode(), hashlib.sha256).hexdigest()[:40] if "@" in v else None


def phone_key(value: str | None) -> str | None:
    return blind(value) or None


ACCOUNT = {"users": (("email", "email_ix", email_key), ("phone", "phone_ix", phone_key), ("recovery_phone", "recovery_ix", phone_key)),
           "partner_users": (("email", "email_ix", email_key), ("phone", "phone_ix", phone_key)),
           "admins": (("email", "email_ix", email_key), ("phone", "phone_ix", phone_key)),
           "stores": (("owner_email", "owner_ix", email_key),)}


def _attach_accounts() -> None:
    from sqlalchemy import event
    from . import models
    for cls, table in ((models.User, "users"), (models.PartnerUser, "partner_users"), (models.Admin, "admins"), (models.Store, "stores")):
        def _set(mapper, conn, target, _t=table):
            for col, ix, fn in ACCOUNT[_t]:
                setattr(target, ix, fn(getattr(target, col, None)))
        event.listen(cls, "before_insert", _set)
        event.listen(cls, "before_update", _set)


def backfill_accounts(conn) -> int:
    """Fill every account's lookup hashes from its stored contact (plain or encrypted), all at once, at startup:
    sign-in depends on them, so this cannot wait for the hourly task. Idempotent; quick for thousands of rows."""
    from sqlalchemy import text as _text
    n = 0
    for table, cols in ACCOUNT.items():
        names = ", ".join([c for c, _, _ in cols] + [x for _, x, _ in cols])
        rows = conn.execute(_text(f"SELECT id, {names} FROM {table}")).all()
        k = len(cols)
        for row in rows:
            vals, have, sets = list(row[1:1 + k]), list(row[1 + k:]), {}
            for (col, ix, fn), raw in zip(cols, vals):
                try:
                    plain = decrypt_str(raw, f"{table}.{col}") if isinstance(raw, str) and raw.startswith(PREFIX) else raw
                except Exception:
                    continue                         # unreadable under the current keys: leave its hash as it is
                sets[ix] = fn(plain)
            if all(sets.get(x, h) == h for (_, x, _), h in zip(cols, have)):
                continue
            conn.execute(_text(f"UPDATE {table} SET " + ", ".join(f"{k} = :{k}" for k in sets) + " WHERE id = :id"), {**sets, "id": row[0]})
            n += 1
    return n
