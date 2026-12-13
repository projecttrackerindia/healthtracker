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


class EncText(TypeDecorator):
    """A text column stored encrypted. Python sees plain str; the database sees e1:… ciphertext."""

    impl = Text
    cache_ok = True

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
    "tokens": ("member", "why", "vitals"),
    "orders": ("address", "member", "addr", "items", "rating_note", "verify_note", "visit_note"),
    "lab_visits": ("patient", "results", "referred"),
    "people": ("name",),
    "users": ("name",),
    "scheme_cards": ("insurer", "plan", "terms", "claims"),
    "claim_files": ("name", "what", "docs"),
    "my_doctors": ("name", "note"),
}
