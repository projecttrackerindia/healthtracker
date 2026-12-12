"""Post-quantum protection (Urban Health, 11 Dec 2026).

What a quantum computer would actually break here is the public-key part: the key exchange that sets up a
connection and the signatures that prove who wrote something. AES-256 and SHA-256 keep about 128 bits of
strength even against one, so the bulk encryption stays as it is. This module adds the two pieces that need
changing, each as a *hybrid* — a classical algorithm and a NIST post-quantum one together, so the result is
at least as strong as the stronger of the two and nothing gets weaker if either is ever found to be flawed:

* seal / open_  — envelope encryption. Every blob gets a fresh key agreed with both X25519 and ML-KEM-768
  (FIPS 203), combined with SHA3-256 (the X-Wing construction), then AES-256-GCM. Records written now cannot
  be "harvested now and decrypted later".
* sign / verify — Ed25519 together with ML-DSA-65 (FIPS 204). Both must pass. Used for signed lab reports and
  for the AI switch audit trail.

The connection itself is protected by the web server: Caddy negotiates X25519MLKEM768 for TLS 1.3.

Keys. Nothing new has to be stored to deploy this: the private keys are derived from PQC_SEED (64 hex) or,
without it, from DATA_KEY, exactly like the existing at-rest key. DATA_KEY_PREV and the SECRET_KEY-derived
legacy key are tried on open, so a rotation works the same way it always has.

This is software post-quantum cryptography. It is not quantum key distribution, which needs dedicated
fibre and photon hardware between the two ends and cannot be done in an app.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
from functools import lru_cache

from cryptography.hazmat.primitives.asymmetric import mldsa, mlkem
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

MAGIC = b"q1"
X_LEN, CT_LEN, N_LEN = 32, 1088, 12
HEAD = len(MAGIC) + X_LEN + CT_LEN + N_LEN
XWING_LABEL = b"\\.//^\\"            # the X-Wing domain separator (draft-connolly-cfrg-xwing-kem)
ALG = "Ed25519+ML-DSA-65"
KEM = "X25519+ML-KEM-768"


# ------------------------------------------------------------------------------------------------ keys
def _roots() -> list[bytes]:
    """32-byte roots, current first. PQC_SEED wins; otherwise the same keys the at-rest encryption uses."""
    out: list[bytes] = []
    seed = os.getenv("PQC_SEED", "").strip()
    if seed:
        try:
            b = bytes.fromhex(seed)
            if len(b) == 32:
                out.append(b)
        except ValueError:
            print("[pqc] PQC_SEED is not 64 hex characters; using DATA_KEY instead", flush=True)
    from .family import keys
    for k in keys():
        if k not in out:
            out.append(k)
    return out


def _derive(root: bytes, what: bytes, n: int) -> bytes:
    return hashlib.shake_256(b"urbanhealth-pqc-v1|" + what + b"|" + root).digest(n)


class _Keys:
    __slots__ = ("x", "xp", "k", "kp", "ed", "dsa", "kid")

    def __init__(self, root: bytes):
        self.x = X25519PrivateKey.from_private_bytes(_derive(root, b"x25519", 32))
        self.xp = self.x.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        self.k = mlkem.MLKEM768PrivateKey.from_seed_bytes(_derive(root, b"mlkem768", 64))
        self.kp = self.k.public_key()
        self.ed = Ed25519PrivateKey.from_private_bytes(_derive(root, b"ed25519", 32))
        self.dsa = mldsa.MLDSA65PrivateKey.from_seed_bytes(_derive(root, b"mldsa65", 32))
        self.kid = hashlib.sha256(self.xp + self.kp.public_bytes_raw()).hexdigest()[:16]


@lru_cache(maxsize=8)
def _keys(root: bytes) -> _Keys:
    return _Keys(root)


def current() -> _Keys:
    return _keys(_roots()[0])


def _all() -> list[_Keys]:
    return [_keys(r) for r in _roots()]


# ------------------------------------------------------------------------------------------------ hybrid KEM
def _combine(ss_m: bytes, ss_x: bytes, ct_x: bytes, pk_x: bytes) -> bytes:
    return hashlib.sha3_256(XWING_LABEL + ss_m + ss_x + ct_x + pk_x).digest()


def seal(data: bytes, aad: bytes) -> bytes:
    """q1 | ephemeral X25519 public key | ML-KEM-768 ciphertext | nonce | AES-256-GCM(data). About 1.1 KB of overhead."""
    k = current()
    eph = X25519PrivateKey.generate()
    ct_x = eph.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    ss_x = eph.exchange(X25519PublicKey.from_public_bytes(k.xp))
    ss_m, ct_m = k.kp.encapsulate()
    key = _combine(ss_m, ss_x, ct_x, k.xp)
    nonce = secrets.token_bytes(N_LEN)
    return MAGIC + ct_x + ct_m + nonce + AESGCM(key).encrypt(nonce, data, aad)


def is_sealed(blob: bytes) -> bool:
    return blob[:2] == MAGIC and len(blob) > HEAD


def open_(blob: bytes, aad: bytes) -> bytes:
    if not is_sealed(blob):
        raise ValueError("not a q1 blob")
    i = len(MAGIC)
    ct_x, ct_m, nonce, body = blob[i:i + X_LEN], blob[i + X_LEN:i + X_LEN + CT_LEN], blob[HEAD - N_LEN:HEAD], blob[HEAD:]
    last: Exception | None = None
    for k in _all():                                     # the current root first, then rotated-out ones
        try:
            ss_x = k.x.exchange(X25519PublicKey.from_public_bytes(ct_x))
            ss_m = k.k.decapsulate(ct_m)                 # ML-KEM never fails here: a wrong key gives a wrong secret
            return AESGCM(_combine(ss_m, ss_x, ct_x, k.xp)).decrypt(nonce, body, aad)
        except Exception as e:                           # wrong root: GCM tag fails, try the next
            last = e
    raise last or ValueError("cannot open")


# ------------------------------------------------------------------------------------------------ hybrid signatures
def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def sign(data: bytes, context: str) -> dict:
    """Both signatures over SHA-512(context || data). Small enough to keep beside a record (about 4.4 KB in base64)."""
    k = current()
    msg = hashlib.sha512(context.encode() + b"\x00" + data).digest()
    return {"alg": ALG, "kid": k.kid, "ctx": context,
            "ed25519": _b64(k.ed.sign(msg)), "mldsa65": _b64(k.dsa.sign(msg))}


def verify(data: bytes, sig: dict) -> bool:
    """True only when both halves verify against one of our keys. A signature with either half missing is refused."""
    if not isinstance(sig, dict) or sig.get("alg") != ALG or not sig.get("ed25519") or not sig.get("mldsa65"):
        return False
    msg = hashlib.sha512(str(sig.get("ctx", "")).encode() + b"\x00" + data).digest()
    try:
        e, d = _unb64(sig["ed25519"]), _unb64(sig["mldsa65"])
    except Exception:
        return False
    for k in _all():
        if sig.get("kid") and not hmac.compare_digest(sig["kid"], k.kid):
            continue
        try:
            k.ed.public_key().verify(e, msg)
            k.dsa.public_key().verify(d, msg)
            return True
        except Exception:
            continue
    return False


def public_info() -> dict:
    """What we publish so anyone can check a signed report: algorithm names, key id and the two public keys."""
    k = current()
    return {"kem": KEM, "sig": ALG, "kid": k.kid, "tls": "X25519MLKEM768 (TLS 1.3, hybrid)",
            "ed25519": _b64(k.ed.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)),
            "mldsa65": _b64(k.dsa.public_key().public_bytes_raw()),
            "atRest": _at_rest()}


def _at_rest() -> str:
    from .family import pqc_writes
    return ("AES-256-GCM per record, key agreed with X25519+ML-KEM-768" if pqc_writes()
            else "AES-256-GCM (post-quantum records readable; writing them switches on with PQC_AT_REST=1)")


def selftest() -> dict:
    """Run at start-up: a round trip of both primitives. A broken crypto library must stop the release, not a family's save."""
    blob = seal(b"uh-selftest", b"t")
    ok_kem = open_(blob, b"t") == b"uh-selftest"
    s = sign(b"uh-selftest", "selftest")
    ok_sig = verify(b"uh-selftest", s) and not verify(b"uh-selftesT", s)
    return {"kem": ok_kem, "sig": ok_sig}
