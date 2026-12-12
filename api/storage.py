"""Encrypted file storage for a family's documents (reports, prescriptions, card scans).

Bytes are encrypted with AES-GCM (same DATA_KEY as the household state) before they leave the server process, then kept in
an S3-compatible bucket when S3_BUCKET is set (Cloudflare R2, AWS S3 Mumbai, Backblaze B2...) and otherwise in the
database table `files` (fine for a small launch; move to a bucket before files grow past a few GB).
"""
from __future__ import annotations

import os
import re
import secrets

from .family import _key, open_with_keys

MAX_FILE = 15 * 1024 * 1024
PREFIX = os.getenv("S3_PREFIX", "tht/")


_CLIENT: dict = {}


def _s3():
    """Cached: botocore reads its service model off disk on every client build, which is tens of milliseconds
    of file I/O we were paying on every upload and download."""
    if not os.getenv("S3_BUCKET"):
        return None
    if _CLIENT.get("c") is not None:
        return _CLIENT["c"]
    import boto3  # imported lazily: only needed when a bucket is configured

    from botocore.config import Config

    # "when_required": recent boto3 adds CRC checksum headers that Google Cloud Storage's S3 interop (and some other S3 clones) reject
    cfg = {"s3": {"addressing_style": os.getenv("S3_ADDRESSING", "auto")}}
    # an upload with no timeout can hold a worker until the socket gives up; these are generous but finite
    cfg["connect_timeout"] = int(os.getenv("S3_CONNECT_TIMEOUT", "5"))
    cfg["read_timeout"] = int(os.getenv("S3_READ_TIMEOUT", "30"))
    cfg["retries"] = {"max_attempts": 2, "mode": "standard"}
    try:
        conf = Config(request_checksum_calculation="when_required", response_checksum_validation="when_required", **cfg)
    except TypeError:  # older botocore without those options
        conf = Config(**cfg)
    kw = {"region_name": os.getenv("S3_REGION", "auto"), "config": conf}
    if os.getenv("S3_ENDPOINT"):
        kw["endpoint_url"] = os.getenv("S3_ENDPOINT")
    if os.getenv("S3_ACCESS_KEY"):
        kw["aws_access_key_id"] = os.getenv("S3_ACCESS_KEY")
        kw["aws_secret_access_key"] = os.getenv("S3_SECRET_KEY")
    _CLIENT["c"] = boto3.client("s3", **kw)
    return _CLIENT["c"]


def backend() -> str:
    return "s3" if os.getenv("S3_BUCKET") else "db"


def seal(data: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    from .family import pqc_writes
    if pqc_writes():                                # hybrid X25519 + ML-KEM-768 envelope (api/pqc.py); f1 still reads; see family.pqc_writes
        from . import pqc
        return pqc.seal(data, b"tht-file-v1")
    nonce = secrets.token_bytes(12)
    return b"f1" + nonce + AESGCM(_key()).encrypt(nonce, data, b"tht-file-v1")


def unseal(blob: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if blob[:2] == b"q1":
        from . import pqc
        return pqc.open_(blob, b"tht-file-v1")
    if blob[:2] != b"f1":
        raise ValueError("unknown file blob")
    return open_with_keys(blob[14:], blob[2:14], b"tht-file-v1")


def sniff(data: bytes) -> str | None:
    """The real type from the first bytes. Only documents and photos are accepted anywhere in the app."""
    if data[:5] == b"%PDF-":
        return "application/pdf"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[4:12] in (b"ftypheic", b"ftypheix", b"ftypmif1", b"ftypmsf1", b"ftypheis", b"ftyphevc"):
        return "image/heic"
    return None


def checked(data: bytes, name: str) -> tuple[str, str]:
    """For anything a person or partner uploads: the real type from the bytes (never the browser's label) and a
    clean file name. Anything that is not a PDF or a photo is refused."""
    from fastapi import HTTPException
    real = sniff(data)
    if not real:
        raise HTTPException(415, "Only PDF or photo files (JPG, PNG, WebP, HEIC) can be uploaded")
    clean = "".join(ch for ch in (name or "file") if ch.isprintable() and ch not in '\\/:*?"<>|')[:120] or "file"
    return real, clean


PDF_DANGER = (b"/JavaScript", b"/JS", b"/OpenAction", b"/Launch", b"/EmbeddedFile", b"/RichMedia", b"/XFA", b"/AA", b"/SubmitForm", b"/GoToR", b"/ImportData")
MAX_PAGES = 50


def _pdf_danger(data: bytes) -> bool:
    body = re.sub(rb"#([0-9A-Fa-f]{2})", lambda m: bytes([int(m.group(1), 16)]), data)   # /J#61vaScript tricks
    return any(re.search(re.escape(k) + rb"(?![A-Za-z])", body) for k in PDF_DANGER)


_ANNOT_DROP = {"/FileAttachment", "/RichMedia", "/Screen", "/Movie", "/Sound", "/Widget", "/3D"}


def _pdf_clean(data: bytes) -> bytes | None:
    """Rebuild the PDF from its pages only: the document catalogue (open actions, named scripts, embedded files,
    forms) is not copied, and page/annotation actions are removed. Returns None if it cannot be read."""
    import io
    try:
        from pypdf import PdfReader, PdfWriter
        from pypdf.generic import ArrayObject, NameObject
        r = PdfReader(io.BytesIO(data))
        if r.is_encrypted and not r.decrypt(""):
            return None
        if len(r.pages) > MAX_PAGES:
            return None
        w = PdfWriter()
        for pg in r.pages:
            pg = w.add_page(pg)
            for k in ("/AA",):
                if k in pg:
                    del pg[NameObject(k)]
            if "/Annots" in pg:
                keep = ArrayObject()
                for a in pg["/Annots"]:
                    o = a.get_object()
                    if o.get("/Subtype") in _ANNOT_DROP:
                        continue
                    for k in ("/A", "/AA"):
                        if k in o:
                            del o[NameObject(k)]
                    keep.append(a)
                pg[NameObject("/Annots")] = keep
        out = io.BytesIO()
        w.write(out)
        return out.getvalue()
    except Exception:
        return None


def safe_document(data: bytes, mime: str) -> bytes:
    """Refuse PDFs that can run anything or are locked; re-save photos as plain pixels (drops hidden payloads and
    the GPS location in camera metadata). Returns the bytes to store."""
    from fastapi import HTTPException
    if mime == "application/pdf":
        if _pdf_danger(data):
            # Hospital and lab systems often add an open-action or form script. Rather than turn the report away,
            # keep only the pages (text, pictures, links' rectangles) and drop every action, script and attachment.
            data = _pdf_clean(data)
            if data is None or _pdf_danger(data):
                raise HTTPException(415, "This PDF could not be opened safely. Upload a photo or screenshot of it instead.")
        body = re.sub(rb"#([0-9A-Fa-f]{2})", lambda m: bytes([int(m.group(1), 16)]), data)
        if b"/Encrypt" in body:
            raise HTTPException(415, "This PDF is password-protected. Save an unlocked copy and upload that.")
        pages = len(re.findall(rb"/Type\s*/Page(?![s\w])", body))
        if pages > MAX_PAGES:
            raise HTTPException(413, f"PDFs up to {MAX_PAGES} pages")
        return data
    if mime == "image/heic":
        return data                      # decoded only by the reader; never served as anything but a download
    try:
        import io
        from PIL import Image, ImageOps
        Image.MAX_IMAGE_PIXELS = 60_000_000
        im = Image.open(io.BytesIO(data))
        im.verify()
        im = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
        if min(im.size) < 40:
            raise HTTPException(415, "This image is too small to read. Take a clearer photo.")
        out = io.BytesIO()
        im.save(out, "JPEG", quality=88, optimize=True)
        return out.getvalue()
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(415, "This image could not be opened. Take the photo again.")


def virus_scan(data: bytes) -> None:
    """ClamAV over clamd when CLAMD_HOST is set (INSTREAM). A hit refuses the file; an unreachable scanner does not
    block uploads but is logged."""
    host = os.getenv("CLAMD_HOST")
    if not host:
        return
    import socket
    import struct
    from fastapi import HTTPException
    try:
        with socket.create_connection((host, int(os.getenv("CLAMD_PORT", "3310"))), timeout=8) as s:
            s.sendall(b"zINSTREAM\0")
            for i in range(0, len(data), 65536):
                c = data[i:i + 65536]
                s.sendall(struct.pack("!L", len(c)) + c)
            s.sendall(struct.pack("!L", 0))
            r = s.recv(512)
        if b"FOUND" in r:
            raise HTTPException(415, "This file was flagged by the virus scan and was not saved.")
    except HTTPException:
        raise
    except Exception as e:
        print("[upload] virus scan unavailable:", type(e).__name__, flush=True)


MEDICAL_WORDS = re.compile(r"(?i)\b(test|result|report|range|reference|patient|doctor|dr\.?|hospital|clinic|diagnos|lab|laborator|pathology|specimen|sample|mg|mg/dl|g/dl|mmol|iu|rx|tab|tablet|cap|syrup|dose|blood|urine|serum|scan|x-?ray|mri|ct|ultrasound|ecg|prescription|medicine|sign)")


# Tools that draw or retouch documents. A real lab report comes out of the lab's system or a phone camera / scanner
# app; one that passed through these was changed by someone, which is worth saying out loud before anyone relies on it.
EDITORS = re.compile(rb"(?i)(photoshop|gimp|canva|picsart|snapseed|lightroom|pixlr|fotor|photo ?editor|illustrator|inkscape|affinity|paint\.net|"
                     rb"pdfescape|sejda|pdffiller|dochub|pdf ?editor|pdf ?element|smallpdf edit|foxit phantom|nitro pro|xodo)")
WORDPROC = re.compile(rb"(?i)/(producer|creator)\s*\((microsoft\W*word|libreoffice writer|writer|wps writer|google docs)")


def edit_signals(data: bytes, mime: str) -> list[str]:
    """Signs that a document was edited after it was made. Run on the bytes as uploaded (before photos are re-saved,
    which drops the metadata). Signals, not proof: a person sees them and decides; nothing is refused for them."""
    out: list[str] = []
    head = data[:262144] + data[-65536:]
    m = EDITORS.search(head)
    if m:
        out.append(f"Passed through an editing app ({m.group(1).decode('latin-1', 'ignore').strip().title()})")
    if mime == "application/pdf":
        if WORDPROC.search(head):
            out.append("Made in a word processor, not a lab or hospital system")
        try:
            import io as _io
            from pypdf import PdfReader
            md = PdfReader(_io.BytesIO(data)).metadata or {}
            c, mo = str(md.get("/CreationDate") or ""), str(md.get("/ModDate") or "")
            dc, dm = re.sub(r"\D", "", c)[:14], re.sub(r"\D", "", mo)[:14]
            if len(dc) >= 8 and len(dm) >= 8 and dm[:8] > dc[:8]:
                out.append("Changed after it was created")
        except Exception:
            pass
        if data.count(b"%%EOF") > 1 and re.search(rb"(?s)%%EOF.*?/Contents", data[data.find(b"%%EOF") + 5:] or b""):
            out.append("Pages were changed after the file was first saved")
    return list(dict.fromkeys(out))


def looks_medical(text: str) -> bool:
    return len(MEDICAL_WORDS.findall(text or "")) >= 3


def put(db, household_id: str, file_id: str, data: bytes, mime: str, name: str, by: str) -> int:
    from .models import StoredFile, now

    blob = seal(data)
    key = f"{PREFIX}{household_id}/{file_id}"
    s3 = _s3()
    if s3:
        s3.put_object(Bucket=os.getenv("S3_BUCKET"), Key=key, Body=blob, ContentType="application/octet-stream")
    row = db.get(StoredFile, (household_id, file_id))
    if row:
        row.size, row.mime, row.name, row.updated, row.blob = len(data), mime, name, now(), (None if s3 else blob)
    else:
        db.add(StoredFile(household_id=household_id, file_id=file_id, size=len(data), mime=mime, name=name, by_user=by, blob=None if s3 else blob, where="s3" if s3 else "db"))
    return len(data)


def get(db, household_id: str, file_id: str):
    from .models import StoredFile

    row = db.get(StoredFile, (household_id, file_id))
    if not row:
        return None
    if row.where == "s3":
        s3 = _s3()
        if not s3:
            raise RuntimeError("file is in the bucket but S3 is not configured")
        blob = s3.get_object(Bucket=os.getenv("S3_BUCKET"), Key=f"{PREFIX}{household_id}/{file_id}")["Body"].read()
    else:
        blob = row.blob
    return row, unseal(blob)


def delete(db, household_id: str, file_id: str) -> bool:
    from .models import StoredFile

    row = db.get(StoredFile, (household_id, file_id))
    if not row:
        return False
    if row.where == "s3":
        s3 = _s3()
        if s3:
            try:
                s3.delete_object(Bucket=os.getenv("S3_BUCKET"), Key=f"{PREFIX}{household_id}/{file_id}")
            except Exception as e:
                print("[storage] s3 delete failed:", str(e)[:200], flush=True)
    db.delete(row)
    return True


def delete_household(db, household_id: str) -> int:
    from sqlalchemy import select

    from .models import StoredFile

    rows = db.scalars(select(StoredFile).where(StoredFile.household_id == household_id)).all()
    for r in rows:
        delete(db, household_id, r.file_id)
    return len(rows)
