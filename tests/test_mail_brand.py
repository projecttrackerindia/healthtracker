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


def test_code_block_shows_digits():
    html = mailbrand.code_block("482913")
    for d in "482913":
        assert f">{d}<" in html


def test_code_mail_is_branded():
    from api import messaging
    html = messaging._html("123456", "signup")
    assert "/brand/png/user-logo.png" in html
    assert "Welcome to Urban Health" in html
    assert "123456" in html
