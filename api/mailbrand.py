"""Email layout (14 Dec 2026): every email Urban Health sends uses this one plain frame.

Design rule (blueprint UH-06): the thing the reader came for comes first, then nothing. No banners, no tinted boxes,
no marketing. A sign-in code is never put in the subject or the preview line, so a locked phone shows nothing useful.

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
    """The code, as one large number. Nothing around it: it is the only thing the reader came for."""
    return (f'<p style="margin:4px 0 18px;font:700 40px/1.1 ui-monospace,Menlo,Consolas,monospace;letter-spacing:.14em;color:{INK}">'
            f'{esc(code)}</p>')


def note(text: str, tone: str = "info") -> str:
    """A plain second paragraph. No tinted boxes: colour is kept for what can be acted on."""
    return f'<p style="margin:14px 0 0;font:14px/1.6 {FONT};color:{MUTED}">{text}</p>'


def wrap(title: str, body_html: str, preheader: str = "", footer_note: str = "", lead: str = "") -> str:
    """The full email: small logo, then `lead` (a code goes here, before any words), the title, the message, one line of sender."""
    base = _base()
    logo = (f'<img src="{base}/brand/png/user-logo.png" width="126" height="24" alt="Urban Health" '
            f'style="display:block;border:0;outline:none;height:24px;width:126px;font:700 16px {FONT};color:{INK}">')
    pre = (f'<div style="display:none;max-height:0;overflow:hidden;opacity:0;color:transparent">{esc(preheader)}'
           + "&#847;&zwnj;&nbsp;" * 40 + "</div>") if preheader else ""
    extra = f'<p style="margin:0 0 6px">{footer_note}</p>' if footer_note else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light only"><meta name="supported-color-schemes" content="light only"><title>{esc(title)}</title></head>
<body style="margin:0;padding:0;background:#ffffff;-webkit-text-size-adjust:100%">{pre}
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="#ffffff"><tr><td align="center" style="padding:32px 20px">
 <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="max-width:480px">
  <tr><td style="padding:0 0 28px"><a href="{base}" style="text-decoration:none">{logo}</a></td></tr>
  <tr><td style="font:16px/1.6 {FONT};color:{INK}">
   {lead}<h1 style="margin:0 0 10px;font:600 18px/1.35 {FONT};color:{INK}">{esc(title)}</h1>
   {body_html}
  </td></tr>
  <tr><td style="padding:28px 0 0;border-top:0;font:12px/1.6 {FONT};color:{MUTED}">
   <div style="height:1px;background:{LINE};margin:0 0 16px;font-size:0;line-height:0">&nbsp;</div>
   {extra}<p style="margin:0">Urban Health, Chennai · <a href="mailto:support@urbanhealth.in" style="color:{MUTED}">support@urbanhealth.in</a></p>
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
