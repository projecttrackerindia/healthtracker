"""Branded email layout: logo, escaping, and every mail path uses it."""
from api import mailbrand


def test_wrap_has_logo_and_footer():
    html = mailbrand.wrap("Your sign-in code", "<p>hi</p>", preheader="Code inside")
    assert "/brand/png/user-logo.png" in html
    assert 'alt="Urban Health"' in html
    assert "support@urbanhealth.in" in html
    assert "Code inside" in html
    assert "Health Tracker" not in html and "Project Tracker" not in html


def test_text_to_html_escapes():
    html = mailbrand.text_to_html("Hi <b>", "line <script>alert(1)</script>\nnext")
    assert "<script>" not in html
    assert "&lt;script&gt;" in html


def test_code_block_shows_the_code_once():
    html = mailbrand.code_block("482913")
    assert html.count("482913") == 1


def test_code_mail_is_plain_and_code_comes_first():
    from api import messaging
    html = messaging._html("123456", "signup")
    assert "/brand/png/user-logo.png" in html
    assert "Welcome to Urban Health" in html
    assert html.index("123456") < html.index("<h1")
    # the preview line and the page title never carry the code
    head = html[:html.index("<table")]
    assert "123456" not in head


def test_code_subject_never_carries_the_code(monkeypatch):
    from api import messaging
    seen = {}

    class _S:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def starttls(self, *a, **k): pass
        def ehlo(self, *a, **k): pass
        def login(self, *a, **k): pass
        def send_message(self, m, *a, **k): seen["subject"] = m["Subject"]
    import smtplib
    monkeypatch.setattr(smtplib, "SMTP", _S)
    monkeypatch.setattr(smtplib, "SMTP_SSL", _S)
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    monkeypatch.setenv("SMTP_HOST", "smtp.example.test")
    monkeypatch.setenv("SMTP_USER", "u@example.test")
    monkeypatch.setenv("SMTP_PASS", "x")
    messaging.send_email("someone@example.test", "654321", "login")
    assert seen["subject"] and "654321" not in seen["subject"]
