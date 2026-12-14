"""One door (blueprint UH-01): the new sign-in is behind a switch, and it reuses the existing sign-in calls."""
import re
from pathlib import Path

APP = (Path(__file__).resolve().parents[1] / "web" / "uh.html").read_text(encoding="utf-8")


def _fn(name: str) -> str:
    i = APP.index(f"function {name}(")
    return APP[i:APP.index("\nfunction ", i + 10)] if "\nfunction " in APP[i + 10:] else APP[i:]


def test_switch_is_off_unless_this_browser_turned_it_on():
    body = _fn("doorOn")
    assert "localStorage.getItem('uh-door')==='1'" in body
    assert "catch(_){return false}" in body


def test_old_pages_hand_over_only_when_the_switch_is_on():
    assert "async function authPage(mode){mode=mode||'signin';if(doorOn())return doorPage();" in APP
    assert "function newAcctPage(out){if(doorOn())return doorName(out);" in APP
    assert re.search(r"async function codePage\(kind,r\)\{rsStop\(\);if\(doorOn\(\)&&kind==='otp'", APP)


def test_the_door_uses_the_same_server_calls():
    door = APP[APP.index("function doorOn()"):APP.index("/* Password sign-in, with")]
    for url in ("/api/v1/auth/otp/start", "/api/v1/auth/otp/verify", "/api/v1/auth/otp/create", "/api/v1/auth/code/send"):
        assert url in door
    # consent stays an explicit tick, and no inline handlers (strict CSP)
    assert 'name="terms" required' in door
    assert not re.search(r"\son[a-z]+=\"", door)
    assert "data-on" not in door
