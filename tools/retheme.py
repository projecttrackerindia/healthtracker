"""One look on every screen (11 Dec 2026): the hospital desk's design, applied to the pages built before it.

The desk, the hall TV and the kiosk (Dec 2026) use the new design: Inter / Inter Tight, cool slate greys, one blue
(#1D5BD8 with a #2E6BF0 → #1A4FC4 gradient on primary buttons), 14 px button corners, 24 px cards. The family app,
the partner portal (shop, lab, hospital), admin, the technician app and the website were built on the older one:
Manrope / SF, warm Apple greys, an app purple (#5B45E0), a partner teal (#0B8A7C), Apple status colours and pill
buttons. This tool moves those pages onto the new design in place:

  1. colours   every old brand colour (purple, teal, Signal Blue used as a UI colour) becomes the desk's blue, warm
               greys become the desk's slate greys, Apple status colours become the desk's status colours. Exact
               desk tokens where one exists, the same lightness on the slate/blue hue otherwise.
  2. fonts     Manrope / SF Pro / -apple-system stacks become the desk's Inter stack.
  3. a theme block at the end of each page's styles: the desk's @font-face, Inter Tight for headings, the desk's
               page background, 14 px buttons and the blue gradient on primary buttons.

Colours that MEAN something are left alone: the anatomy models (organs2.js, fetal.js, the 3D pages' scene colours),
pregnancy pink, the violet used for AI and vitals, chart category colours, and the logo tile, which stays Signal Blue
#2F5BFF exactly as on the desk. Running it twice changes nothing the second time.

    python tools/retheme.py          # rewrite the pages
    python tools/retheme.py --check  # say what would change, write nothing
"""
from __future__ import annotations

import colorsys
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MARK = "/* theme: hospital desk design, one look on every screen (tools/retheme.py) */"

# Pages on the older design. FULL: brand, greys and status colours. SAFE: brand and greys only, for pages whose
# status-looking reds, ambers and greens are also anatomy or chart colours.
FULL = ["partner/index.html", "web/pdesk.js", "web/phost.js", "admin/index.html", "tech/index.html", "web/uh.html",
        "web/food.js", "web/geopick.js", "web/i18n.js", "site/index.html", "site/home/index.html", "site/home/bag.html",
        "site/home/policies.html", "site/privacy.html", "site/terms.html", "site/404.html", "site/delete-account.html",
        "site/report.html", "site/authfx.js", "web/tour/index.html"]
SAFE = ["web/body.html", "web/eye.html", "web/baby.html", "web/kid.html", "web/organs2.js",
        # pages the server writes itself (a shared report, an upload link, the public partner pages, labels)
        # (not api/tech.py, api/labdesk.py or api/people.py: their colours are blood-tube caps and avatar colours)
        "api/public_pages.py", "api/share2.py", "api/uplink.py", "api/booking.py"]
WITH_THEME_BLOCK = ["partner/index.html", "admin/index.html", "tech/index.html", "web/uh.html", "site/index.html",
                    "site/home/index.html", "site/home/bag.html", "site/home/policies.html", "site/privacy.html",
                    "site/terms.html", "site/404.html", "site/delete-account.html", "site/report.html", "web/tour/index.html",
                    "web/body.html", "web/eye.html", "web/baby.html", "web/kid.html"]

# ---- the desk's tokens --------------------------------------------------------------------------------------------
BRAND, BRAND_DK, BRAND_LT, BRAND_TINT, BRAND_TEXT = "#1D5BD8", "#1A4FC4", "#2E6BF0", "#E8EFFD", "#1D4FB8"
EXACT = {
    # brand: app purple, partner teal, Signal Blue as a UI colour, Apple blues
    "#5B45E0": BRAND, "#5B46E0": BRAND, "#5E5CE6": BRAND, "#0B8A7C": BRAND, "#0E8A7C": BRAND, "#0D8577": BRAND, "#2F5BFF": BRAND,
    "#3A63E0": BRAND, "#3B6BF5": BRAND_LT, "#2C54EC": BRAND, "#1E46E0": BRAND_DK, "#1E3FCC": BRAND_DK, "#0071E3": BRAND,
    "#0077ED": BRAND_DK, "#2B95FF": BRAND_LT, "#0A5BB5": BRAND_TEXT, "#0058B0": BRAND_TEXT, "#0058B9": BRAND_TEXT, "#0060C0": BRAND_TEXT,
    "#4A48C8": BRAND_DK, "#4B49C8": BRAND_DK, "#4B48C9": BRAND_DK, "#3A3AE0": BRAND, "#7D7BF0": "#5B8CFF", "#5B7CFF": "#5B8CFF",
    "#7B95FF": "#5B8CFF", "#0E9B8C": BRAND, "#0F9F8F": BRAND_DK, "#14B8A6": BRAND_LT, "#13B5A3": BRAND_LT, "#14A595": BRAND,
    "#0B6E63": "#163E92", "#0B6B60": "#163E92", "#0B6B5F": "#163E92", "#0B6B58": "#163E92", "#0F766E": "#163E92", "#1A9E85": BRAND,
    "#3FBFAE": "#5B8CFF", "#2DD4BF": "#5B8CFF", "#5EEAD4": "#9FB8F5", "#4FD1C5": "#5B8CFF",
    # brand tints
    "#EFECFD": BRAND_TINT, "#F0F0FE": BRAND_TINT, "#F2F1FF": "#EEF3FD", "#EEEEFF": "#EEF3FD", "#EEEEFE": "#EEF3FD", "#E8F2F0": BRAND_TINT,
    "#DDF3EE": BRAND_TINT, "#E6F4F2": BRAND_TINT, "#E6F4F1": BRAND_TINT, "#E3F4F0": BRAND_TINT, "#EEF8F6": "#EEF3FD", "#EEF1FA": BRAND_TINT,
    "#E8F1FD": BRAND_TINT, "#EAF0FF": BRAND_TINT, "#EEF2FF": "#EEF3FD", "#EAF3FF": BRAND_TINT, "#EEF4FF": "#EEF3FD", "#EAF2FF": BRAND_TINT,
    # ink and greys
    "#1D1D1F": "#0B1220", "#111214": "#0B1220", "#1C1C1E": "#0B1220", "#0A0C12": "#0B1220", "#0F1220": "#0B1220", "#0B0B10": "#0B1220",
    "#2C2C2E": "#1F2937", "#3A3A3C": "#3D4654", "#3C3C43": "#3D4654", "#3A3C42": "#3D4654", "#2B2F3D": "#3D4654", "#424245": "#3D4654",
    "#45464D": "#3D4654", "#515154": "#5B6474", "#5C5E66": "#5B6474", "#55555B": "#5B6474", "#5F6577": "#5B6474", "#646B7E": "#5B6474",
    "#636366": "#5B6474", "#6E6E73": "#646D7E", "#6B6E76": "#646D7E", "#6B6B76": "#646D7E", "#86868B": "#646D7E", "#8E8E93": "#7A8394",
    "#9A9BA2": "#8A93A3", "#A1A1A6": "#A3ABB8", "#AEAEB2": "#A3ABB8", "#B0B0B5": "#A3ABB8", "#B4B6BC": "#B9C0CC", "#B9BAC0": "#B9C0CC",
    "#C7C7CC": "#B9C0CC", "#C9CBD1": "#C9D0DB", "#D1D1D6": "#D5D9E1", "#D2D2D7": "#D5D9E1", "#DCDCE0": "#D5D9E1", "#E3E3E8": "#E2E6ED",
    "#E5E5EA": "#E6E9EF", "#E8E8ED": "#E6E9EF", "#E3E3DF": "#E2E6ED", "#E6E6E1": "#E6E9EF", "#E9E9E6": "#E6E9EF", "#ECECE8": "#E6E9EF",
    "#ECECEF": "#EEF0F4", "#EEEEF0": "#EEF0F4", "#EFEFEC": "#EEF0F4", "#F0F0F3": "#EEF0F4", "#F2F2EF": "#F1F3F7", "#F2F2F5": "#F1F3F7",
    "#F2F2F7": "#F1F3F7", "#F5F5F7": "#F3F5F9", "#F4F5F8": "#F3F5F9", "#F7F7F5": "#F6F7FA", "#F7F7F9": "#F6F7FA", "#F8F8FB": "#F6F7FA",
    "#FBFBFA": "#FBFBFD", "#F6F6F8": "#F6F7FA", "#F8F8FA": "#F6F7FA", "#F9F9FB": "#FBFBFD", "#ECEAF3": "#EEF0F4", "#E4E2EC": "#E6E9EF",
    "#DCDAE5": "#D5D9E1", "#F5F4FA": "#F6F7FA", "#EEEEFB": "#EEF0F4",
}
STATUS = {
    "#34C759": "#16A34A", "#30D158": "#16A34A", "#22C55E": "#16A34A", "#1A7F37": "#116634", "#248A3D": "#116634", "#1E7B3C": "#116634",
    "#15803D": "#116634", "#E8F8EE": "#E7F6EC", "#E3F5E8": "#E7F6EC", "#E6F4EA": "#E7F6EC", "#E8F5EC": "#E7F6EC",
    "#FF3B30": "#E5484D", "#FF453A": "#E5484D", "#C4291C": "#B42318", "#B3261E": "#B42318", "#E5352B": "#D92D20", "#E5383B": "#D92D20",
    "#FF9F0A": "#F59E0B", "#FF9500": "#F59E0B", "#9A5B00": "#8A4B00", "#8A5200": "#8A4B00", "#B25000": "#B45309", "#B54708": "#B45309",
    "#FFF4E5": "#FFF4E0", "#FFF8EC": "#FFF4E0", "#FFF1E6": "#FFF4E0",
}
RGB = {(91, 69, 224): (29, 91, 216), (94, 92, 230): (29, 91, 216), (47, 91, 255): (29, 91, 216), (11, 138, 124): (29, 91, 216),
       (14, 155, 140): (29, 91, 216), (29, 29, 31): (11, 18, 32), (17, 18, 20): (11, 18, 32), (0, 113, 227): (29, 91, 216)}
FONT_OLD = re.compile(r"""(?:["']?Manrope["']?\s*,\s*)?(?:-apple-system|["']?SF Pro(?: Display| Text)?["']?|BlinkMacSystemFont)(?:\s*,\s*(?:-apple-system|BlinkMacSystemFont|["']?SF Pro(?: Display| Text)?["']?|["']?Segoe UI["']?|["']?Helvetica Neue["']?|Roboto|Helvetica|Arial|system-ui|ui-sans-serif|["']?Inter["']?))*""")
FONT_MANROPE = re.compile(r"""["']?Manrope["']?""")
INTER = 'Inter,Noto Sans Tamil,Noto Sans Telugu,Noto Sans Devanagari,ui-sans-serif,system-ui,sans-serif'   # unquoted: it lands inside JS strings of either quote
LOGO_ANY = re.compile(r'(<rect width=\\?["\']64\\?["\'] height=\\?["\']64\\?["\'] rx=\\?["\']16\\?["\'] fill=\\?["\'])#(?:1D5BD8|5B45E0|0B8A7C)', re.I)
LOGO_TILE = re.compile(r'(rx=\\?["\']1[46]\\?["\'] fill=\\?["\'])#2F5BFF', re.I)

THEME = MARK + """
@font-face{font-family:Inter;src:url(/a/inter.3100e775.woff2) format('woff2');font-weight:100 900;font-display:swap}
@font-face{font-family:"Inter Tight";src:url(/a/intertight.77fefe8c.woff2) format('woff2');font-weight:100 900;font-display:swap}
:root{--uh-f:""" + INTER + """;--uh-ft:"Inter Tight",Inter,ui-sans-serif,system-ui,sans-serif;--uh-brand:#1D5BD8;--uh-grad:linear-gradient(180deg,#2E6BF0,#1A4FC4)}
body{font-family:var(--uh-f);-webkit-font-smoothing:antialiased;text-rendering:optimizeLegibility}
h1,h2,h3{font-family:var(--uh-ft);letter-spacing:-.02em}
:focus-visible{outline:3px solid rgba(29,91,216,.45);outline-offset:2px}
"""
# per page: the buttons and page background, written against that page's own class names
EXTRA = {
    "partner/index.html": """html:not([data-theme=dark]) body{background:radial-gradient(900px 420px at 100% -8%,#E4ECFF,transparent 70%),#F3F5F9}
.btn{border-radius:14px!important;font-weight:700!important}.btn.sm{border-radius:12px!important}
.btn.p,.login .btn.p{background:var(--uh-grad)!important;color:#fff!important;border:0!important;box-shadow:0 8px 18px rgba(29,91,216,.28)!important}
.btn.p:hover,.login .btn.p:hover{background:var(--uh-grad)!important;box-shadow:0 10px 22px rgba(29,91,216,.36)!important}
.login .btn{border-radius:14px!important}""",
    "admin/index.html": """html:not([data-theme=dark]) body{background:radial-gradient(900px 420px at 100% -8%,#E4ECFF,transparent 70%),#F3F5F9}
.btn,.fpb .btn,.ovr .btn,.ovn .btn,.ova .btn,.oda .btn,.obe0 .btn,.bag2p .btn{border-radius:14px!important;font-weight:700!important}.btn.sm{border-radius:12px!important}
.btn.p{background:var(--uh-grad)!important;color:#fff!important;border:0!important;box-shadow:0 8px 18px rgba(29,91,216,.28)!important}""",
    "tech/index.html": """html:not([data-theme=dark]) body{background:#F3F5F9}
button.primary,.btn.p,.btn.primary,.p{border-radius:14px}""",
    "web/uh.html": """html:not([data-theme=dark]) body{background:#F3F5F9}
.btn{border-radius:14px!important}.btn.pri,.page.auth .aflow .btn.pri{background:var(--uh-grad)!important;color:#fff!important;box-shadow:0 8px 18px rgba(29,91,216,.28)!important}
.btn.pri:hover,.page.auth .aflow .btn.pri:hover{background:var(--uh-grad)!important}
.page.auth .aflow .btn.sec{border-radius:14px!important}
.two5 button,.labact .btn,.lcta .btn,.medempty .btn,.icsave .btn.pri,.ulw .btn.pri,.u18b .btn,.madd .btn,.vcatch .btn{border-radius:14px!important}""",
}
SITE_BTN = """.btn{border-radius:14px!important}.btn.b,.sheet .btn.b{background:var(--uh-grad)!important;color:#fff!important;box-shadow:0 8px 18px rgba(29,91,216,.28)}"""
for _p in ("site/index.html", "site/home/index.html", "site/home/bag.html", "site/home/policies.html", "site/privacy.html", "site/terms.html",
           "site/404.html", "site/delete-account.html", "site/report.html", "web/tour/index.html"):
    EXTRA.setdefault(_p, SITE_BTN)

# pdesk.js (the shop and lab desk inside the partner portal) writes its own stylesheet: its buttons are pills there
PDESK_EDITS = [(".dk-b{display:inline-flex;align-items:center;justify-content:center;gap:8px;min-height:48px;padding:0 22px;border-radius:999px!important;",
                ".dk-b{display:inline-flex;align-items:center;justify-content:center;gap:8px;min-height:48px;padding:0 22px;border-radius:14px!important;"),
               (".dk-b.p{background:#1D5BD8;color:#fff}", ".dk-b.p{background:linear-gradient(180deg,#2E6BF0,#1A4FC4);color:#fff;box-shadow:0 8px 18px rgba(29,91,216,.28)}"),
               (".dk-b.sm{min-height:40px;padding:0 16px;font-size:14px}", ".dk-b.sm{min-height:40px;padding:0 16px;font-size:14px;border-radius:12px!important}")]

LOGOS = {"partner-logo.svg": "user-logo.svg", "partner-logo-white.svg": "user-logo-white.svg", "admin-logo.svg": "user-logo.svg",
         "admin-logo-white.svg": "user-logo-white.svg", "partner-icon.svg": "user-icon.svg", "admin-icon.svg": "user-icon.svg",
         "partner-icon-maskable.svg": "user-icon-maskable.svg", "partner-mark.svg": "user-mark.svg", "admin-mark.svg": "user-mark.svg"}
LOGO_FILES = ["partner/index.html", "partner/sw.js", "web/phost.js", "tech/index.html", "tech/manifest.webmanifest", "admin/index.html",
              "desk/index.html", "counter/index.html"]


def _case(orig: str, new: str) -> str:
    return new.lower() if orig[1:] == orig[1:].lower() and any(c.isalpha() for c in orig[1:]) else new


def map_hex(table: dict, text: str) -> tuple[str, int]:
    n = 0

    def sub(m):
        nonlocal n
        h = m.group(0).upper()
        if h in table and table[h] != h:
            n += 1
            return _case(m.group(0), table[h])
        return m.group(0)
    return re.sub(r"#[0-9a-fA-F]{6}\b", sub, text), n


def slate(r: int, g: int, b: int) -> tuple[int, int, int] | None:
    """A warm or neutral grey the tables above do not name: the desk's slate grey at the same lightness. Cool greys
    (already slate), white, black and anything with real colour (beige, skin, paper) are left as they are."""
    if (r, g, b) in ((255, 255, 255), (0, 0, 0)):
        return None
    h, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
    if s >= 0.16 or (s > 0.02 and 195 <= h * 360 <= 240):
        return None
    if s > 0.02 and not (20 <= h * 360 <= 110 or 240 < h * 360 <= 300):
        return None
    ns = 0.25 if l >= 0.9 else 0.16 if l >= 0.75 else 0.12 if l >= 0.2 else 0.45
    nr, ng, nb = colorsys.hls_to_rgb(220 / 360, l, ns)
    return round(nr * 255), round(ng * 255), round(nb * 255)


def map_slate_hex(text: str) -> tuple[str, int]:
    n = 0

    def sub(m):
        nonlocal n
        h = m.group(0)
        v = slate(int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16))
        if not v:
            return h
        n += 1
        return _case(h, "#%02X%02X%02X" % v)
    return re.sub(r"#[0-9a-fA-F]{6}\b", sub, text), n


def map_slate_rgba(text: str) -> tuple[str, int]:
    n = 0

    def sub(m):
        nonlocal n
        v = slate(*(int(x) for x in m.group(2, 3, 4)))
        if not v:
            return m.group(0)
        n += 1
        return f"{m.group(1)}({v[0]},{v[1]},{v[2]}{m.group(5)}"
    return re.sub(r"(rgba?)\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})(\s*[,)])", sub, text), n


def map_rgba(text: str) -> tuple[str, int]:
    n = 0

    def sub(m):
        nonlocal n
        k = tuple(int(x) for x in m.group(2, 3, 4))
        if k in RGB:
            n += 1
            r, g, b = RGB[k]
            return f"{m.group(1)}({r},{g},{b}{m.group(5)}"
        return m.group(0)
    return re.sub(r"(rgba?)\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})(\s*[,)])", sub, text), n


def map_fonts(text: str) -> tuple[str, int]:
    n = 0

    def sub(m):
        nonlocal n
        n += 1
        return INTER
    text = FONT_OLD.sub(sub, text)
    text, k = FONT_MANROPE.subn("Inter", text)
    return text, n + k


SHELLS = {"web/uh.html": "app-shell.css", "site/index.html": "signin-shell.css"}  # pages whose folder holds other pages too


def shell_css(rel: str) -> str:
    """The desk's layout for a page that has its own shell file in tools/theme/ (partner portal, admin)."""
    name = SHELLS.get(rel, rel.split("/")[0] + "-shell.css")
    f = ROOT / "tools" / "theme" / name
    return f.read_text(encoding="utf-8") if f.is_file() else ""


def add_theme(text: str, extra: str, rel: str = "") -> tuple[str, bool]:
    """The theme goes in its own <style id="uh-theme"> just before </body>: the last stylesheet on the page, so it wins
    over every earlier one (several pages keep later stylesheets in the body). Rewritten in place on every run, so a
    change to the theme or a shell file lands by running this again."""
    block = '<style id="uh-theme">' + THEME + (extra + "\n" if extra else "") + shell_css(rel) + "</style>"
    old = re.search(r'<style id="uh-theme">.*?</style>', text, re.S)
    if old:
        if old.group(0) == block:
            return text, False
        return text[:old.start()] + block + text[old.end():], True
    legacy = THEME + (extra + "\n" if extra else "")
    if legacy in text:                                   # the first version put it inside the head's last stylesheet
        text = text.replace(legacy, "", 1)
    i = text.rfind("</body>")
    if i < 0:
        return text, False
    return text[:i] + block + "\n" + text[i:], True


def run(write: bool) -> dict:
    report = {}
    table_full = {**EXACT, **STATUS}
    for rel in FULL + SAFE:
        p = ROOT / rel
        if not p.is_file():
            continue
        src = p.read_text(encoding="utf-8")
        t = LOGO_TILE.sub(lambda m: m.group(1) + "#2F5BFX", src)            # keep the logo tile Signal Blue
        t, a = map_hex(table_full if rel in FULL else EXACT, t)
        t = t.replace("#2F5BFX", "#2F5BFF")
        t = LOGO_ANY.sub(lambda m: m.group(1) + "#2F5BFF", t)               # every logo tile in the logo's own blue
        t, b = map_rgba(t)
        if rel in FULL:                                                       # never on the anatomy pages
            t, a2 = map_slate_hex(t)
            t, b2 = map_slate_rgba(t)
            a, b = a + a2, b + b2
        t, c = map_fonts(t)
        added = False
        if rel in WITH_THEME_BLOCK:
            t, added = add_theme(t, EXTRA.get(rel, ""), rel)
        if rel == "web/pdesk.js":
            for old, new in PDESK_EDITS:
                t = t.replace(old, new)
        if t != src:
            report[rel] = {"colours": a, "rgba": b, "fonts": c, "theme": added}
            if write:
                p.write_text(t, encoding="utf-8")
    for rel in LOGO_FILES:
        p = ROOT / rel
        if not p.is_file():
            continue
        src = p.read_text(encoding="utf-8")
        t = src
        for old, new in LOGOS.items():
            t = t.replace("/" + old, "/" + new)
        t = re.sub(r"/brand/png/(?:partner|admin)-(icon[\w-]*\.png)", r"/brand/png/user-\1", t)
        if t != src:
            report.setdefault(rel, {})["logos"] = True
            if write:
                p.write_text(t, encoding="utf-8")
    return report


if __name__ == "__main__":
    out = run(write="--check" not in sys.argv)
    for k, v in out.items():
        print(f"{k:28} {v}")
    print(f"{len(out)} file(s) {'would change' if '--check' in sys.argv else 'changed'}")
