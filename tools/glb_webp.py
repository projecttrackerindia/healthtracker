"""Re-encode the JPEG/PNG textures inside .glb models as WebP, at the same resolution.

    python tools/glb_webp.py site/home/m/*.glb            # rewrites each model, prints old -> new size
    python tools/glb_webp.py --check site/home/m/*.glb    # exit 1 if any model still carries JPEG/PNG textures

Geometry, materials and animation are untouched: only the image bytes change, and the textures point at them through
EXT_texture_webp (three.js r160's GLTFLoader reads it; every browser that runs the 3D homepage decodes WebP).
Normal maps are kept at a higher quality than colour maps, because compression noise in a normal map shows as
shimmer in the lighting. A texture whose WebP would not be smaller keeps its original bytes.

A model whose name carries a content hash (name.1a2b3c4d.glb) is renamed to its new hash, and the old name is
printed so the page that lists it can be updated (tools/site3d.py's MODELS map in site/home/index.html).
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import struct
import sys
from pathlib import Path

from PIL import Image

GLB, JSON_CHUNK, BIN_CHUNK = 0x46546C67, 0x4E4F534A, 0x004E4942


def read(p: Path) -> tuple[dict, bytes]:
    b = p.read_bytes()
    magic, _, _ = struct.unpack_from("<III", b, 0)
    assert magic == GLB, f"{p.name}: not a .glb"
    off, j, binc = 12, None, b""
    while off < len(b):
        ln, kind = struct.unpack_from("<II", b, off)
        data = b[off + 8: off + 8 + ln]
        if kind == JSON_CHUNK:
            j = json.loads(data)
        elif kind == BIN_CHUNK:
            binc = data
        off += 8 + ln
    assert j is not None
    return j, binc


def write(j: dict, binc: bytes) -> bytes:
    js = json.dumps(j, separators=(",", ":")).encode()
    js += b" " * (-len(js) % 4)
    binc += b"\0" * (-len(binc) % 4)
    body = struct.pack("<II", len(js), JSON_CHUNK) + js + struct.pack("<II", len(binc), BIN_CHUNK) + binc
    return struct.pack("<III", GLB, 2, 12 + len(body)) + body


def to_webp(data: bytes, normal: bool) -> bytes | None:
    """The WebP bytes, or None when WebP would not be smaller (the original is then kept)."""
    im = Image.open(io.BytesIO(data))
    im.load()
    if im.mode not in ("RGB", "RGBA"):
        im = im.convert("RGBA" if "A" in im.mode else "RGB")
    out = io.BytesIO()
    im.save(out, "WEBP", quality=86 if normal else 82, method=6)
    new = out.getvalue()
    return new if len(new) < len(data) else None


def is_normal(j: dict, img_index: int, name: str) -> bool:
    if "normal" in name.lower():
        return True
    tex = {i for i, t in enumerate(j.get("textures", [])) if t.get("source") == img_index}
    return any(m.get("normalTexture", {}).get("index") in tex for m in j.get("materials", []))


def convert(p: Path) -> tuple[int, int, Path]:
    j, binc = read(p)
    imgs = j.get("images", [])
    todo = [i for i, im in enumerate(imgs) if im.get("mimeType") in ("image/jpeg", "image/png") and "bufferView" in im]
    if not todo:
        return len(p.read_bytes()), len(p.read_bytes()), p
    bvs = j["bufferViews"]
    # every region of the binary chunk (buffer 0): plain bufferViews and meshopt-compressed streams
    regions = []                                   # (old offset, length, setter, payload or None)
    for bi, bv in enumerate(bvs):
        if bv.get("buffer", 0) == 0:
            regions.append([bv.get("byteOffset", 0), bv["byteLength"], ("bv", bi), None])
        mo = bv.get("extensions", {}).get("EXT_meshopt_compression")
        if mo and mo.get("buffer", 0) == 0:
            regions.append([mo.get("byteOffset", 0), mo["byteLength"], ("mo", bi), None])
    new_imgs = {}
    for i in todo:
        bi = imgs[i]["bufferView"]
        bv = bvs[bi]
        old = binc[bv.get("byteOffset", 0): bv.get("byteOffset", 0) + bv["byteLength"]]
        w = to_webp(old, is_normal(j, i, imgs[i].get("name", "")))
        if w is not None:
            new_imgs[bi] = w
    todo = [i for i in todo if imgs[i]["bufferView"] in new_imgs]
    if not todo:
        return p.stat().st_size, p.stat().st_size, p
    for r in regions:
        if r[2][0] == "bv" and r[2][1] in new_imgs:
            r[3] = new_imgs[r[2][1]]
    regions.sort(key=lambda r: r[0])
    out = bytearray()
    for off, ln, (kind, bi), payload in regions:
        out += b"\0" * (-len(out) % 4)
        data = payload if payload is not None else binc[off: off + ln]
        target = bvs[bi] if kind == "bv" else bvs[bi]["extensions"]["EXT_meshopt_compression"]
        target["byteOffset"] = len(out)
        target["byteLength"] = len(data)
        out += data
    j["buffers"][0]["byteLength"] = len(out)
    for i in todo:
        imgs[i]["mimeType"] = "image/webp"
    for t in j.get("textures", []):
        if t.get("source") in todo:
            t.setdefault("extensions", {})["EXT_texture_webp"] = {"source": t["source"]}
    used = j.setdefault("extensionsUsed", [])
    if "EXT_texture_webp" not in used:
        used.append("EXT_texture_webp")
    new = write(j, bytes(out))
    before = p.stat().st_size
    m = re.fullmatch(r"(.+)\.[0-9a-f]{8}\.glb", p.name)
    dest = p.with_name(f"{m.group(1)}.{hashlib.sha256(new).hexdigest()[:8]}.glb") if m else p
    dest.write_bytes(new)
    if dest != p:
        p.unlink()
    return before, len(new), dest


def convert_would_shrink(p: Path) -> bool:
    j, binc = read(p)
    for i, im in enumerate(j.get("images", [])):
        if im.get("mimeType") in ("image/jpeg", "image/png") and "bufferView" in im:
            bv = j["bufferViews"][im["bufferView"]]
            o = bv.get("byteOffset", 0)
            if to_webp(binc[o:o + bv["byteLength"]], is_normal(j, i, im.get("name", ""))) is not None:
                return True
    return False


def main(argv: list[str]) -> int:
    check = "--check" in argv
    files = [Path(a) for a in argv if a != "--check"]
    bad = 0
    for p in files:
        if p.read_bytes()[:4] != b"glTF":
            continue                                  # e.g. a sound clip kept beside the models
        j, _ = read(p)
        legacy = [im for im in j.get("images", []) if im.get("mimeType") in ("image/jpeg", "image/png")]
        if check:
            if legacy and convert_would_shrink(p):
                print(f"{p}: {len(legacy)} JPEG/PNG texture(s)")
                bad += 1
            continue
        if not legacy:
            continue
        before, after, dest = convert(p)
        print(f"{p.name} -> {dest.name}  {before/1e6:.2f} MB -> {after/1e6:.2f} MB")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
