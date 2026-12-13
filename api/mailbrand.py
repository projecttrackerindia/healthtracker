"""Branded email layout (13 Dec 2026): every email Urban Health sends uses this one frame.

Email clients are not browsers: no SVG (Gmail drops it), no external CSS, no flexbox. So this is table layout with inline
styles, a PNG logo served from urbanhealth.in (with alt text styled as the wordmark, for clients that block images until
asked), a hidden preheader (the grey preview line in the inbox list), and a plain footer that says who sent it and why.
Colours: brand blue #2F5BFF on white, ink #0F1220, muted #5F6577, page #F3F5FA.
"""
from __future__ import annotations

import html as _h
import os

BLUE, INK, MUTED, PAGE, LINE = "#2F5BFF", "#0F1220", "#5F6577", "#F3F5FA", "#E6E9F2"
FONT = "Inter,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"


def _base() -> str:
    return (os.getenv("PUBLIC_URL") or "https://urbanhealth.in").rstrip("/")


def esc(s) -> str:
    return _h.escape(str(s or ""), quote=True)


def button(label: str, url: str) -> str:
    """A bulletproof button: a table cell with the colour, so Outlook shows it too."""
    return (f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:22px 0 6px"><tr>'
            f'<td bgcolor="{BLUE}" style="border-radius:12px">'
            f'<a href="{esc(url)}" style="display:inline-block;padding:14px 26px;font:600 15px/1 {FONT};color:#ffffff;text-decoration:none;border-radius:12px">{esc(label)}</a>'
            f'</td></tr></table>')


def code_block(code: str) -> str:
    """The six digits, large and spaced, each in its own box; selectable as one number."""
    cells = "".join(f'<td style="padding:0 4px"><div style="width:44px;height:56px;line-height:56px;text-align:center;border:1px solid {LINE};'
                    f'border-radius:12px;background:#F7F9FF;font:700 28px/56px ui-monospace,Menlo,Consolas,monospace;color:{INK}">{esc(c)}</div></td>'
                    for c in str(code))
    return (f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:18px 0 8px"><tr>{cells}</tr></table>'
            f'<p style="margin:0;font:13px/1.5 {FONT};color:{MUTED}">Or copy: <b style="color:{INK};letter-spacing:.08em">{esc(code)}</b></p>')


def note(text: str, tone: str = "info") -> str:
    bg, bd = {"info": ("#F2F5FF", "#D9E2FF"), "warn": ("#FFF7ED", "#FED7AA"), "ok": ("#ECFDF3", "#BBF7D0")}.get(tone, ("#F2F5FF", "#D9E2FF"))
    return (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:18px 0 0"><tr>'
            f'<td style="background:{bg};border:1px solid {bd};border-radius:12px;padding:12px 14px;font:13px/1.55 {FONT};color:{INK}">{text}</td></tr></table>')


def wrap(title: str, body_html: str, preheader: str = "", footer_note: str = "") -> str:
    """The full email: logo header, white card with the message, and the footer."""
    base = _base()
    logo = (f'<img src="{base}/brand/png/user-logo.png" width="168" height="32" alt="Urban Health" '
            f'style="display:block;border:0;outline:none;height:32px;width:168px;font:700 20px {FONT};color:{BLUE}">')
    pre = (f'<div style="display:none;max-height:0;overflow:hidden;opacity:0;color:transparent">{esc(preheader)}'
           + "&#847;&zwnj;&nbsp;" * 40 + "</div>") if preheader else ""
    extra = f'<p style="margin:0 0 8px">{footer_note}</p>' if footer_note else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light only"><meta name="supported-color-schemes" content="light only"><title>{esc(title)}</title></head>
<body style="margin:0;padding:0;background:{PAGE};-webkit-text-size-adjust:100%">{pre}
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="{PAGE}" style="background:{PAGE}"><tr><td align="center" style="padding:28px 12px">
 <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="max-width:560px">
  <tr><td style="padding:4px 8px 18px"><a href="{base}" style="text-decoration:none">{logo}</a></td></tr>
  <tr><td bgcolor="#ffffff" style="background:#ffffff;border:1px solid {LINE};border-radius:20px;padding:32px 28px;font:15px/1.6 {FONT};color:{INK}">
   <h1 style="margin:0 0 12px;font:700 22px/1.3 {FONT};color:{INK}">{esc(title)}</h1>
   {body_html}
  </td></tr>
  <tr><td style="padding:20px 10px 8px;font:12px/1.6 {FONT};color:{MUTED};text-align:center">
   {extra}<p style="margin:0 0 6px"><b style="color:{INK}">Urban Health</b> · your family's health, on one body · Chennai, India</p>
   <p style="margin:0 0 6px">Records are encrypted and stored in India. We never ask for a code or password on a call.</p>
   <p style="margin:0"><a href="{base}/app" style="color:{BLUE};text-decoration:none">Open the app</a> &nbsp;·&nbsp;
   <a href="{base}/privacy" style="color:{BLUE};text-decoration:none">Privacy</a> &nbsp;·&nbsp;
   <a href="mailto:support@urbanhealth.in" style="color:{BLUE};text-decoration:none">support@urbanhealth.in</a></p>
  </td></tr>
 </table>
</td></tr></table></body></html>"""


def text_to_html(subject: str, text: str) -> str:
    """Emails written as plain text (partner alerts, admin notes) get the same frame: paragraphs kept, links made clickable."""
    import re
    paras = [p.strip() for p in (text or "").split("\n\n") if p.strip()]
    out = []
    for p in paras:
        s = esc(p).replace("\n", "<br>")
        s = re.sub(r"(https?://[^\s<]+)", lambda m: f'<a href="{m.group(1)}" style="color:{BLUE}">{m.group(1)}</a>', s)
        out.append(f'<p style="margin:0 0 14px">{s}</p>')
    return wrap(subject, "".join(out), preheader=(paras[0][:110] if paras else ""))
