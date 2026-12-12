#!/usr/bin/env python3
"""Which English words on the family app have no Tamil, Telugu or Hindi yet.

    python tools/i18n_check.py                 # summary: missing per language
    python tools/i18n_check.py --list ta       # every missing Tamil string, with the line it comes from
    python tools/i18n_check.py --json out.json # everything, for scripts (translation batches)

How the app translates (web/i18n.js): it is written in English, and in another language a watcher swaps every visible
text node, and the placeholder / aria-label / title of every element, for its translation as the page renders. A text
node is looked up whole (trimmed): the exact string, then case-insensitively, then the language's pattern rules
("^(\\d+) of (\\d+) done$"), then "Weekday, 3 March" dates, then a leading symbol is set aside ("◎ Use current
location"), then "a · b · c" is looked up part by part. Anything inside data-noi18n, <script>, <style>, <textarea> or
<code> is left alone (names, codes, things people typed). The tables are web/i18n.js itself plus the language packs
web/i18n/{ta,te,hi}.js (UHL_PACK). Code can also call UHL.t('…') for text it builds itself.

So this script:
 1. reads web/uh.html (and the public pages): the static markup, and every JavaScript string and template literal;
    markup inside literals is split into text nodes and the three translated attributes, the way the browser will;
 2. keeps the ones a person reads (prose, labels, buttons, toasts, dialogs) and drops code (selectors, classes, keys,
    URLs, CSS) — see is_ui(); literal text with ${…} in it is tried with sample values (a name, a number);
 3. asks the real runtime (node runs web/i18n.js + the pack, with a tiny fake DOM) whether each one would be translated.

Strings that must stay English (brand names, units, codes, demo data) go in tools/i18n_allow.txt, one per line.
tests/test_i18n_coverage.py fails when a string is missing in any language, so new screens can't skip translation.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from html import unescape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LANGS = ("ta", "te", "hi")
APP = ROOT / "web" / "uh.html"
ALLOW = ROOT / "tools" / "i18n_allow.txt"
S0, S1 = "\ue000", "\ue001"           # stand-ins for ${…} while markup is split
SENT = re.compile(S0 + r"(\d+)" + S1)

# --------------------------------------------------------------------------------------------- JavaScript literals
_REGEX_AFTER = set("(,=:[!&|?{};+-*%<>~^") | {""}
_REGEX_KW = {"return", "typeof", "case", "do", "else", "in", "of", "new", "delete", "void", "throw", "instanceof", "yield", "await"}


class Lit:
    __slots__ = ("chunks", "exprs", "pos", "tpl", "end")

    def __init__(self, chunks, exprs, pos, tpl, end=0):
        self.chunks, self.exprs, self.pos, self.tpl, self.end = chunks, exprs, pos, tpl, end

    def text(self) -> str:
        out = self.chunks[0]
        for i, c in enumerate(self.chunks[1:]):
            out += f"{S0}{i}{S1}" + c
        return out


_ESC = {"n": "\n", "t": "\t", "r": "\r", "b": "", "f": "", "v": "", "0": ""}


def _unescape_js(s: str) -> str:
    def rep(m):
        e = m.group(1)
        if e[0] == "u":
            h = e[2:-1] if e[1] == "{" else e[1:]
            try:
                return chr(int(h, 16))
            except ValueError:
                return ""
        if e[0] == "x":
            return chr(int(e[1:], 16))
        if e[0] == "\n":
            return ""
        return _ESC.get(e, e)
    return re.sub(r"\\(u\{[0-9a-fA-F]+\}|u[0-9a-fA-F]{4}|x[0-9a-fA-F]{2}|\n|.)", rep, s, flags=re.S)


def lex(src: str, base: int = 0, out: list | None = None) -> list:
    """Every string and template literal in src (nested ones too), as Lit objects. Skips comments and regex literals."""
    out = [] if out is None else out
    _lex(src, 0, len(src), base, out, top=True)
    return out


def _lex(s: str, i: int, n: int, base: int, out: list, top: bool) -> int:
    """Scan s[i:n]. When not top, stop at the '}' closing a ${ expression and return its index."""
    prev = ""            # last significant token (punctuator char or identifier) to tell regex from division
    depth = 0
    while i < n:
        c = s[i]
        if c in " \t\r\n":
            i += 1
            continue
        if c == "/" and i + 1 < n and s[i + 1] == "/":
            j = s.find("\n", i)
            i = n if j < 0 else j
            continue
        if c == "/" and i + 1 < n and s[i + 1] == "*":
            j = s.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if c in "'\"":
            j = i + 1
            while j < n and s[j] != c:
                if s[j] == "\\":
                    j += 1
                elif s[j] == "\n":
                    break
                j += 1
            out.append(Lit([_unescape_js(s[i + 1:j])], [], base + i, False, base + j + 1))
            i = j + 1
            prev = "a"
            continue
        if c == "`":
            i = _tpl(s, i, n, base, out)
            prev = "a"
            continue
        if c == "/":
            if prev in _REGEX_AFTER or prev in _REGEX_KW:
                j, cls = i + 1, False
                while j < n:
                    ch = s[j]
                    if ch == "\\":
                        j += 2
                        continue
                    if ch == "[":
                        cls = True
                    elif ch == "]":
                        cls = False
                    elif ch == "/" and not cls:
                        break
                    elif ch == "\n":
                        break
                    j += 1
                i = j + 1
                while i < n and s[i].isalpha():
                    i += 1
                prev = "a"
                continue
            prev = "/"
            i += 1
            continue
        if c.isalnum() or c in "_$":
            j = i
            while j < n and (s[j].isalnum() or s[j] in "_$"):
                j += 1
            prev = s[i:j] if s[i:j] in _REGEX_KW else "a"
            i = j
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            if not top and depth == 0:
                return i
            depth -= 1
        if c in ")]":
            prev = "a"
        elif c == "}":
            prev = "}"
        else:
            prev = c
        i += 1
    return i


def _tpl(s: str, i: int, n: int, base: int, out: list) -> int:
    start = i
    i += 1
    chunks, exprs, cur = [], [], []
    while i < n:
        c = s[i]
        if c == "\\":
            cur.append(s[i:i + 2])
            i += 2
            continue
        if c == "`":
            chunks.append(_unescape_js("".join(cur)))
            out.append(Lit(chunks, exprs, base + start, True, base + i + 1))
            return i + 1
        if c == "$" and i + 1 < n and s[i + 1] == "{":
            chunks.append(_unescape_js("".join(cur)))
            cur = []
            j = _lex(s, i + 2, n, base, out, top=False)
            exprs.append(s[i + 2:j])
            i = j + 1
            continue
        cur.append(c)
        i += 1
    chunks.append(_unescape_js("".join(cur)))
    out.append(Lit(chunks, exprs, base + start, True))
    return n


# --------------------------------------------------------------------------------------------- markup in literals
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr", "path", "circle", "rect", "line", "polyline", "polygon", "ellipse", "stop", "use"}
SKIPTAG = {"script", "style", "textarea", "code", "noscript"}
ATTRS = ("placeholder", "aria-label", "title")
TAG = re.compile(r"<(/?)([a-zA-Z][\w:-]*)((?:[^>\"']|\"[^\"]*\"|'[^']*')*)>", re.S)
ATTR = re.compile(r"([\w:-]+)\s*=\s*(\"[^\"]*\"|'[^']*')")
HAS_TAG = re.compile(r"<(/?[a-zA-Z][\w-]*)(\s|>|/)|" + S1 + r"\s*>")


def markup_parts(text: str):
    """Split a string of markup into ('text'|'attr', value, skipped) parts the way the browser would build nodes."""
    parts = []
    stack: list[tuple[str, bool]] = []          # (tag, skip)
    pos = 0
    skip_depth = 0

    def skipping():
        return any(sk for _, sk in stack)

    for m in TAG.finditer(text):
        if m.start() > pos:
            parts.append(("text", text[pos:m.start()], skipping()))
        pos = m.end()
        close, tag, rest = m.group(1), m.group(2).lower(), m.group(3)
        if close:
            for k in range(len(stack) - 1, -1, -1):
                if stack[k][0] == tag:
                    del stack[k:]
                    break
            continue
        attrs = {a.lower(): unescape(v[1:-1]) for a, v in ATTR.findall(rest)}
        sk = tag in SKIPTAG or "data-noi18n" in rest or "contenteditable" in rest.lower()
        if not (skipping() or sk):
            for a in ATTRS:
                if a in attrs and not (tag == "svg" or tag in VOID and tag not in ("input", "img")) or (a in attrs and tag in ("input", "img")):
                    parts.append(("attr", attrs[a], False))
        if tag in VOID or rest.rstrip().endswith("/"):
            continue
        stack.append((tag, sk))
    del skip_depth
    if pos < len(text):
        parts.append(("text", text[pos:], skipping()))
    return parts


# --------------------------------------------------------------------------------------------- what counts as words
CODEY = re.compile(r"^[\w.#\[\]=:>*+~() ,'\"-]*$")
CSS = re.compile(r"(^|[\s;{])[a-z-]+\s*:\s*[^;]+;|\b\d+(px|rem|em|vh|vw|ms|deg|%)\b|rgba?\(|var\(--|^#[0-9a-fA-F]{3,8}$|cubic-bezier|!important")
URLISH = re.compile(r"^(/|\.?/|https?:|data:|mailto:|tel:|blob:|#[a-z])|\.(js|css|png|svg|json|html|webp|glb|pdf|mp3|woff2?)(\?|$)|@[a-z0-9-]+\.[a-z]")
# function calls whose string arguments are never shown to a person
NOT_UI_CALL = re.compile(r"(querySelector(All)?|getElementById|closest|matches|classList\.(add|remove|toggle|contains)|addEventListener|removeEventListener|"
                         r"createElement(NS)?|getAttribute|setAttribute|removeAttribute|hasAttribute|getItem|setItem|removeItem|fetch|api|apiGet|apiPost|post|get|put|del|"
                         r"\$\$?|Q|qs|qsa|startsWith|endsWith|includes|indexOf|split|join|replace|test|match|postMessage|dispatchEvent|Event|CustomEvent|"
                         r"toLocaleString|toLocaleDateString|toLocaleTimeString|Intl\.\w+|console\.\w+|track|log|emit|on|off|go|nav|route|open|insertAdjacentHTML|"
                         r"localStorage\.\w+|sessionStorage\.\w+|setProperty|getPropertyValue|codeOf|has|svcOn|can|ic|icon|svg|I|mark)\s*\(\s*$")


def words(t: str) -> int:
    return len(re.findall(r"[A-Za-z][a-z’']+|[A-Z]{2,}", t))


def is_ui(t: str, before: str = "", after: str = "", from_markup: bool = False) -> bool:
    """Does this string read as words a person sees (rather than code)?"""
    t = t.strip()
    if not re.search(r"[A-Za-z]{2}", t) or len(t) > 600:
        return False
    if URLISH.search(t) or CSS.search(t) and not from_markup:
        return False
    if "=>" in t or "function(" in t or "&&" in t or "||" in t or re.search(r"\b(const|let|var|return)\s", t):
        return False
    if re.search(r"=[\"']|^<|<[a-z]+\b[^>]*$|://|^\?\w+=|^&\w+=|^[A-Z]{3,}[:;]|^\w+\(.*\)$|[A-Za-z]\($|^\)", t):
        return False                                                   # attributes, tags, URLs, calls, iCal lines
    if re.fullmatch(r"[\w*.+-]+/[\w*.+,/-]+", t) or re.fullmatch(r"[\d.,]+\s*[\w/%µ]+(/[\w]+)?", t):
        return False                                                   # mime types, time zones, "10.4 g/dL"
    if re.fullmatch(r"\S+@\S+", t):
        return False                                                   # UPI ID or address placeholders
    if re.fullmatch(r"[a-z-]+:\S+", t):
        return False                                                   # inline CSS: "color:#8A1C12"
    if re.fullmatch(r"(#[0-9A-Fa-f]{3,8},?\s*)+", t) or re.fullmatch(r"[A-Za-z]+(,[A-Za-z]+)+", t) or re.fullmatch(r"'[a-z-]+'", t):
        return False                                                   # colour pairs, "Diabetolog,Endocrin", CSP words
    if re.fullmatch(r"\(?[a-z-]+\s*:\s*[\w-]+\)?", t) or re.fullmatch(r"[\w-]+\([^ ]*\)?", t):
        return False                                                   # media queries, scale(.35)
    if from_markup:
        return True
    b = before.rstrip()
    if NOT_UI_CALL.search(b) or re.search(r"(===?|!==?|case)\s*$", b) or re.match(r"\s*(===?|!==?)", after):
        return False
    if re.match(r"\s*:", after) and re.search(r"[{,]\s*$", b):        # object key {'Content-Type': …}
        return False
    if re.match(r"\s*in\b", after):
        return False
    if re.fullmatch(r"[a-z0-9_.:-]+", t):                              # keys, ids, classes, event names
        return False
    if re.fullmatch(r"[a-z][a-z0-9-]*( [a-z][a-z0-9-]*)*", t) and ("-" in t or words(t) < 3):
        return False                                                   # "btn primary", "lg-row on"
    if re.fullmatch(r"[a-z]{2}-[A-Z]{2}", t) or re.fullmatch(r"[A-Z0-9_]+", t):                                 # constants: "POST", "SOS"
        return False
    if re.fullmatch(r"[A-Za-z]+[A-Z][A-Za-z]*", t) and not re.fullmatch(r"[A-Z][a-z]+", t):   # camelCase / TitleCase ids
        return False
    if re.search(r"[{};]|\$\{|\b(px|rem)\b", t):
        return False
    return True


def norm(t: str) -> str:
    return re.sub(r"\s+", " ", t).strip()


# --------------------------------------------------------------------------------------------- sample values for ${…}
NUMERIC = re.compile(r"(\b(n|i|k|cnt|count|num|len|length|qty|days?|left|hrs?|mins?|wk|week|weeks|age|yrs?|pct|total|price|amt|amount|fee|kcal|mrp|rs|due|tat|eta|km|m|h|d|size|max|min|step|idx|index|score)\b|toFixed|Math\.|\.length|parseInt|Number\(|\+1\b|\d)")


def sample(expr: str) -> str:
    e = expr.strip()
    lits = re.findall(r"'([^'\\]*)'|\"([^\"\\]*)\"", e)
    if re.search(r"toLocaleString|toFixed|Math\.|Number\(", e) and not re.search(r"[?`]", e):
        return "3"
    if re.match(r"^(UHL\.t|t|L|tr)\(", e):
        return "\u0b85"                                               # already translated: no Latin letters
    if re.search(r"[?|]", e) and re.search(r"(:|\|\|)\s*(''|\"\")\s*\)?$", e):
        return ""                                                     # "cond ? ' · more' : ''": the plain case
    m = re.fullmatch(r"[^'\"?]*\?\s*('[^']*'|\"[^\"]*\")\s*:\s*('[^']*'|\"[^\"]*\")\s*", e)
    if m:
        return m.group(2)[1:-1]
    if lits and not re.search(r"[<`]", e):
        vals = [a or b for a, b in lits if (a or b)]
        texty = [v for v in vals if re.search(r"[A-Za-z]{2}", v)]
        if texty and not re.search(r"\besc\(|\.name\b", e):
            return texty[0]
        if vals and not texty and not NUMERIC.search(e):
            return vals[0]
    if NUMERIC.search(e):
        return "3"
    return "Asha"


TEXT_FUNCS: set[str] = set()      # functions in the page that return plain text, not markup (filled by collect)


def find_text_funcs(src: str) -> set[str]:
    """Names of the page's own functions whose body builds no markup: their result stays in the same text node."""
    out = set()
    for m in re.finditer(r"function\s+([A-Za-z_$][\w$]*)\s*\([^)]*\)\s*\{|(?:const|let|var|,)\s*([A-Za-z_$][\w$]*)\s*=\s*(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>", src):
        name = m.group(1) or m.group(2)
        body = src[m.end():m.end() + 400]
        cut = re.search(r"\n(?:function |const |let |async function )", body)
        body = body[:cut.start()] if cut else body
        if not re.search(r"<[a-zA-Z/]|\bic\(|innerHTML|\bicon\(|svg", body):
            out.add(name)
    return out


def is_markup_expr(expr: str) -> bool:
    e = expr.strip()
    if "<" in e and re.search(r"<[a-zA-Z/]", e):
        return True
    if "`" in e:                                                      # a nested template: markup only if it holds tags
        return bool(re.search(r"<[a-zA-Z/]|\bic\(", e))
    calls = re.findall(r"\b([A-Za-z_$][\w$]*)\(", e)
    std = {"esc", "String", "Number", "Math", "t", "UHL", "split", "join", "slice", "substring", "replace", "trim", "toLowerCase",
           "toUpperCase", "toFixed", "toLocaleString", "toLocaleDateString", "toLocaleTimeString", "padStart", "round", "max", "min",
           "abs", "floor", "ceil", "charAt", "find", "filter"}
    if calls and all(c in TEXT_FUNCS or c in std for c in calls):
        return False
    if re.match(r"^(esc|UHL\.t|t|String|Number|fmt\w*|d\w*Date|dShort|dLong|ago|when|money|rs|inr|ini|first|name\w*|plural|pl)\(", e):
        return False
    if re.match(r"^[\w.$\[\]'\"?:|&!=<> +\-*/%()]+$", e) and not re.search(r"\b[a-zA-Z_]\w*\(", e.replace("Math.", "").replace("Number(", "").replace("String(", "")):
        return False
    return bool(re.search(r"\b[a-zA-Z_][\w.]*\(", e))                 # a call we don't know: assume it may draw markup


# --------------------------------------------------------------------------------------------- collecting
class Item:
    __slots__ = ("key", "line", "kind", "src", "samples")

    def __init__(self, key, line, kind, src, samples=None):
        self.key, self.line, self.kind, self.src, self.samples = key, line, kind, src, samples or [key]


def _line_of(src: str):
    starts = [0]
    for m in re.finditer("\n", src):
        starts.append(m.end())
    import bisect

    return lambda pos: bisect.bisect_right(starts, pos)


def _pieces(text: str, exprs: list[str]):
    """A text node with stand-ins: split where a stand-in draws markup; yield (pattern, [sample texts])."""
    segs, cur = [], []
    last = 0
    for m in SENT.finditer(text):
        i = int(m.group(1))
        e = exprs[i] if i < len(exprs) else ""
        cur.append(("t", text[last:m.start()]))
        if is_markup_expr(e):
            segs.append(cur)
            cur = []
        else:
            cur.append(("e", e))
        last = m.end()
    cur.append(("t", text[last:]))
    segs.append(cur)
    for seg in segs:
        pat = "".join(x if k == "t" else "{}" for k, x in seg)
        if not re.search(r"[A-Za-z]{2}", "".join(x for k, x in seg if k == "t")):
            continue
        # a value can be a name or a number: try the likely one first, then the other (at most 64 variants)
        opts = []
        for k, x in seg:
            if k == "t":
                opts.append([x])
            else:
                first = sample(x)
                lits = [a or b for a, b in re.findall(r"'([^'\\]*)'|\"([^\"\\]*)\"", x) if re.search(r"[A-Za-z]{2}", a or b)][:3]
                opts.append([first] + [v for v in ("3", "Asha", "", *lits) if v != first])
        variants = [""]
        for o in opts:
            variants = [v + w for v in variants for w in o][:64]
        yield norm(pat), [norm(v) for v in variants], [x for k, x in seg if k == "e"]


_OPEN, _CLOSE = "([{", ")]}"


def _operand_fwd(src: str, i: int) -> int:
    """End of a simple operand starting at i (identifier/member/call chain, number), or i if none."""
    n = len(src)
    j = i
    if j < n and src[j] in "!-":
        j += 1
    if j < n and src[j] == "(":
        pass
    elif not (j < n and (src[j].isalnum() or src[j] in "_$")):
        return i
    while j < n:
        c = src[j]
        if c.isalnum() or c in "_$.":
            j += 1
        elif c == "?" and j + 1 < n and src[j + 1] == ".":
            j += 2
        elif c in "([":
            d, q = 0, None
            while j < n:
                ch = src[j]
                if q:
                    if ch == "\\":
                        j += 1
                    elif ch == q:
                        q = None
                elif ch in "'\"`":
                    q = ch
                elif ch in _OPEN:
                    d += 1
                elif ch in _CLOSE:
                    d -= 1
                    if d == 0:
                        j += 1
                        break
                j += 1
        else:
            break
    return j


def _operand_back(src: str, i: int) -> int:
    """Start of a simple operand ending just before i, or i if none."""
    j = i
    while j > 0:
        c = src[j - 1]
        if c.isalnum() or c in "_$.":
            j -= 1
        elif c in ")]":
            d = 0
            while j > 0:
                ch = src[j - 1]
                if ch in _CLOSE:
                    d += 1
                elif ch in _OPEN:
                    d -= 1
                    if d == 0:
                        j -= 1
                        break
                elif ch in "'\"`":
                    return i                     # strings inside a call: give up, too fiddly
                j -= 1
        else:
            break
    return j


def _chains(src: str, lits: list) -> list:
    """Join 'a' + x + 'b' into one pseudo-template (the text the browser will show), so it is checked as a whole."""
    by_start = {L.pos: L for L in lits}
    by_end = {L.end: L for L in lits}
    used: set[int] = set()
    out = []
    for L in sorted(lits, key=lambda x: x.pos):
        if L.pos in used:
            continue
        parts = [("L", L)]
        # backwards
        i = L.pos
        while True:
            k = i
            while k > 0 and src[k - 1] in " \t\n":
                k -= 1
            if k == 0 or src[k - 1] != "+" or (k > 1 and src[k - 2] in "+="):
                break
            k -= 1
            while k > 0 and src[k - 1] in " \t\n":
                k -= 1
            if k in by_end and not by_end[k].tpl:
                P = by_end[k]
                parts.insert(0, ("L", P))
                i = P.pos
                continue
            st = _operand_back(src, k)
            if st == k:
                break
            # a member/call operand; stop if it is preceded by something binding tighter than + (e.g. "x?a:")
            parts.insert(0, ("E", src[st:k]))
            i = st
        # forwards
        j = L.end
        while True:
            k = j
            while k < len(src) and src[k] in " \t\n":
                k += 1
            if k >= len(src) or src[k] != "+" or (k + 1 < len(src) and src[k + 1] in "+="):
                break
            k += 1
            while k < len(src) and src[k] in " \t\n":
                k += 1
            if k in by_start and not by_start[k].tpl:
                P = by_start[k]
                parts.append(("L", P))
                j = P.end
                continue
            if k in by_start and by_start[k].tpl:
                P = by_start[k]
                parts.append(("E", src[k:P.end]))
                j = P.end
                continue
            en = _operand_fwd(src, k)
            if en == k:
                break
            parts.append(("E", src[k:en]))
            j = en
        lit_parts = [p for p in parts if p[0] == "L"]
        if len(parts) == 1 or L.tpl:
            out.append(L)
            continue
        for _, P in lit_parts:
            used.add(P.pos)
        chunks, exprs = [""], []
        for kind, v in parts:
            if kind == "L":
                if v.tpl:
                    exprs.append("`" + v.text() + "`")
                    chunks.append("")
                else:
                    chunks[-1] += v.chunks[0]
            else:
                exprs.append(v)
                chunks.append("")
        out.append(Lit(chunks, exprs, lit_parts[0][1].pos, False, lit_parts[-1][1].end))
    return out


def collect_js(src: str, base_line, offset: int = 0) -> list[Item]:
    items: list[Item] = []
    lits = _chains(src, lex(src))
    for L in lits:
        text = L.text()
        pos = L.pos
        line = base_line(offset + pos)
        before = src[max(0, pos - 60):pos]
        after = src[L.end:L.end + 30]
        if HAS_TAG.search(text) or text.lstrip().startswith("<"):
            for kind, val, skipped in markup_parts(text):
                if skipped:
                    continue
                for pat, smp, ex in _pieces(unescape(val) if kind == "attr" else val.replace("&nbsp;", " "), L.exprs):
                    pat_u = unescape(pat)
                    if not is_ui(pat_u.replace("{}", "X"), from_markup=True):
                        continue
                    items.append(Item(pat_u, line, "markup" if kind == "text" else "attr", "uh", [unescape(x) for x in smp]))
            continue
        for pat, smp, ex in _pieces(text, L.exprs):
            if not is_ui(pat.replace("{}", "X"), before, after):
                continue
            items.append(Item(pat, line, "js", "uh", smp))
    return items


def collect_html(html: str, name: str, include_scripts: bool = True) -> list[Item]:
    """Static markup (outside <script>/<style>) plus every script block's literals."""
    TEXT_FUNCS.clear()
    TEXT_FUNCS.update(find_text_funcs(html))
    line_of = _line_of(html)
    items: list[Item] = []
    blocks = []
    for m in re.finditer(r"<script\b([^>]*)>(.*?)</script>", html, re.S | re.I):
        if "src=" in m.group(1) or "application/ld+json" in m.group(1) or "importmap" in m.group(1):
            continue
        blocks.append((m.start(2), m.group(2)))
    stripped = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", lambda m: "\n" * m.group(0).count("\n"), html, flags=re.S | re.I)
    stripped = re.sub(r"<!--.*?-->", lambda m: "\n" * m.group(0).count("\n"), stripped, flags=re.S)
    stripped = re.sub(r"<head\b.*?</head>", lambda m: "\n" * m.group(0).count("\n"), stripped, flags=re.S | re.I)
    body = stripped
    # static markup: walk with offsets so lines stay right
    for kind, val, skipped in markup_parts(body):
        if skipped:
            continue
        t = norm(unescape(val))
        if t and is_ui(t, from_markup=True):
            items.append(Item(t, 0, "html" if kind == "text" else "attr", name))
    # line numbers for static markup: first occurrence
    for it in items:
        k = it.key.split(" ")[0]
        p = html.find(k)
        it.line = line_of(p) if p >= 0 else 0
    if include_scripts:
        for off, code in blocks:
            for it in collect_js(code, line_of, off):
                it.src = name
                items.append(it)
    return items


def _allow_lines() -> list[str]:
    if not ALLOW.exists():
        return []
    return [ln.strip() for ln in ALLOW.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]


def load_allow() -> set[str]:
    """Whole strings that stay English (brand names, demo names, codes)."""
    return {ln for ln in _allow_lines() if not ln.startswith("~")}


def allow_words() -> set[str]:
    """Words that may stay in Latin script inside translated text: test names, units, brands (lines starting with ~)."""
    return {w for ln in _allow_lines() if ln.startswith("~") for w in ln[1:].split()}


# The family app and the public pages. Each is checked whole: its markup and every script in it, plus the scripts it
# loads that build text (SCRIPTS).
PAGES = ["web/uh.html", "site/home/index.html", "site/home/bag.html", "site/home/policies.html", "site/index.html",
         "site/privacy.html", "site/terms.html", "site/delete-account.html", "site/404.html"]
SCRIPTS = ["site/auth.js", "site/authfx.js"]


def pages() -> list[Path]:
    return [ROOT / p for p in PAGES] + [ROOT / p for p in SCRIPTS]


def collect(paths: list[Path] | None = None) -> list[Item]:
    items: list[Item] = []
    def rel(p: Path) -> str:
        try:
            return str(p.relative_to(ROOT))
        except ValueError:
            return p.name

    for p in paths or pages():
        txt = p.read_text(encoding="utf-8")
        if p.suffix == ".js":
            for it in collect_js(txt, _line_of(txt)):
                it.src = rel(p)
                items.append(it)
        else:
            items += collect_html(txt, rel(p))
    allow = load_allow()
    seen, out = set(), []
    for it in items:
        if "{{" in it.key:                     # {{ENTITY}} and the like: filled in by the server before the page is sent
            it.key = re.sub(r"\{\{[A-Z_]+\}\}", "{}", it.key)
            it.samples = [re.sub(r"\{\{[A-Z_]+\}\}", "Asha", x) for x in it.samples]
            if not re.search(r"[A-Za-z]{2}", it.key.replace("{}", "")):
                continue
        k = it.key
        if k in allow or norm(SENT.sub("", k)) in allow:
            continue
        if (k, tuple(it.samples)) in seen:
            continue
        seen.add((k, tuple(it.samples)))
        out.append(it)
    return out


# --------------------------------------------------------------------------------------------- ask the runtime
NODE_JS = r"""
const fs=require('fs'),vm=require('vm');
const [,, root, lang]=process.argv;
const input=JSON.parse(fs.readFileSync(0,'utf8'));
const store={'uh-lang':lang};
const noop=()=>{};
const el=()=>({style:{},setAttribute:noop,appendChild:noop,addEventListener:noop,querySelector:()=>null,querySelectorAll:()=>[]});
const document={readyState:'complete',currentScript:null,documentElement:{lang:''},head:{appendChild:noop},body:null,
  createElement:el,addEventListener:noop,createTreeWalker:()=>({nextNode:()=>null})};
const ctx={document,localStorage:{getItem:k=>store[k]||null,setItem:(k,v)=>{store[k]=v},removeItem:noop},
  MutationObserver:function(){this.observe=noop;this.takeRecords=()=>[];this.disconnect=noop},NodeFilter:{SHOW_TEXT:4,SHOW_ELEMENT:1,FILTER_REJECT:2,FILTER_ACCEPT:1},
  speechSynthesis:undefined,navigator:{},console,setTimeout:noop,clearTimeout:noop};
ctx.window=ctx;ctx.addEventListener=noop;ctx.fetch=undefined;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(root+'/web/i18n.js','utf8'),ctx);
const pk=root+'/web/i18n/'+lang+'.js';
if(fs.existsSync(pk)) vm.runInContext(fs.readFileSync(pk,'utf8'),ctx);
const U=ctx.window.UHL;
const out={};
for(const s of input){const t=U.t(s);out[s]=(t!==s)||(U.has?U.has(s):false)?t:null}
process.stdout.write(JSON.stringify(out));
"""


def lookup(strings: list[str], lang: str) -> dict:
    node = shutil.which("node")
    if not node:
        raise RuntimeError("node is needed to run web/i18n.js")
    tmp = ROOT / "tools" / ".i18n_node.js"
    tmp.write_text(NODE_JS, encoding="utf-8")
    try:
        r = subprocess.run([node, str(tmp), str(ROOT), lang], input=json.dumps(strings), capture_output=True, text=True, timeout=120)
    finally:
        tmp.unlink(missing_ok=True)
    if r.returncode:
        raise RuntimeError(r.stderr[-2000:])
    return json.loads(r.stdout)


LATIN_WORD = re.compile(r"[A-Za-z][A-Za-z0-9₂’'+-]*[A-Za-z0-9₂+]|[A-Za-z]{2,}")


def leftover_english(original: str, translated: str | None, sample_words: set[str], phrases: tuple = ()) -> bool:
    """True when English a person would read is still on screen: the string had no translation, or a pattern rule
    caught it but left English words in it (names, numbers and allowed words aside)."""
    rest = original if translated is None else translated
    for ph in phrases:
        rest = rest.replace(ph, " ")
    ws = [w for w in LATIN_WORD.findall(rest) if w not in sample_words and re.sub(r"-\d+$|-[A-Z]\d?$", "", w) not in sample_words]
    return bool(ws)


def report(items: list[Item] | None = None) -> dict:
    items = items if items is not None else collect()
    strings = sorted({s for it in items for s in it.samples})
    aw = {"Asha"} | allow_words() | {a for a in load_allow() if " " not in a}
    phrases = tuple(sorted((a for a in load_allow() if " " in a), key=len, reverse=True))
    res = {}
    for lang in LANGS:
        got = lookup(strings, lang)
        miss = {}
        for it in items:                       # missing only when no plausible value gets translated
            if all(leftover_english(s, got.get(s), aw, phrases) for s in it.samples):
                miss.setdefault(it.key, it)
        res[lang] = miss
    return {"items": items, "missing": res}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", metavar="LANG")
    ap.add_argument("--json", metavar="FILE")
    a = ap.parse_args(argv)
    r = report()
    print(f"{len({it.key for it in r['items']})} translatable strings in the family app and public pages")
    for lang in LANGS:
        print(f"  {lang}: {len(r['missing'][lang])} missing")
    if a.list:
        for k, it in sorted(r["missing"][a.list].items(), key=lambda kv: kv[1].line):
            print(f"{it.src}:{it.line}\t{it.kind}\t{k!r}" + (f"\t(sample {it.samples[0]!r})" if it.samples[0] != k else ""))
    if a.json:
        Path(a.json).write_text(json.dumps({lang: {k: {"line": it.line, "kind": it.kind, "sample": it.samples[0], "src": it.src}
                                                  for k, it in r["missing"][lang].items()} for lang in LANGS}, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
