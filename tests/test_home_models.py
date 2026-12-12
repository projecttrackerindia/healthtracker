"""The 3D homepage's model list matches the files on disk, the files are what their names say, and no model still
carries JPEG/PNG textures that WebP would make smaller (tools/glb_webp.py)."""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOME = ROOT / "site" / "home"
sys.path.insert(0, str(ROOT / "tools"))


def _models() -> dict:
    s = (HOME / "index.html").read_text()
    return json.loads(re.search(r"const MODELS=(\{.*?\});", s).group(1))


def test_every_listed_file_exists_and_nothing_is_left_over():
    listed = set(_models().values())
    on_disk = {p.name for p in (HOME / "m").iterdir() if p.suffix in (".glb", ".m4a")}
    assert listed == on_disk


def test_files_are_what_their_names_say():
    for name in _models().values():
        head = (HOME / "m" / name).read_bytes()[:8]
        if name.endswith(".glb"):
            assert head[:4] == b"glTF", name
        else:
            assert name.endswith(".m4a") and head[4:8] == b"ftyp", name


def test_textures_are_webp_where_it_helps():
    import glb_webp
    glbs = [str(HOME / "m" / n) for n in _models().values() if n.endswith(".glb")]
    assert glb_webp.main(["--check", *glbs]) == 0


def test_data_saver_waits_and_low_memory_loads_on_demand():
    s = (HOME / "index.html").read_text()
    assert "const SAVE=" in s and "const LITE=" in s
    assert s.index("const LITE=") < s.index("LITE?1:")          # defined before the renderer uses it
    assert "window.UH3D==='ask'||window.UH3D==='off'" in s       # the 12 s safety net leaves the question up
