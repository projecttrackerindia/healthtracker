"""IndexNow: the key file Bing checks, and no real pings from tests."""
import os

os.environ.setdefault("SECRET_KEY", "test-secret-key-0123456789abcdef0123456789")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_indexnow.db")
os.environ.setdefault("OTP_DEMO", "1")

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402


def test_indexnow_key_file_is_served(monkeypatch):
    monkeypatch.setattr(server, "CANONICAL", "urbanhealth.in")
    monkeypatch.setenv("APP_ENV", "production")
    with TestClient(server.app, base_url="https://urbanhealth.in") as c:
        r = c.get(f"/{server.INDEXNOW_KEY}.txt")
    assert r.status_code == 200 and r.text == server.INDEXNOW_KEY


def test_indexnow_never_pings_from_tests(monkeypatch):
    called = []
    monkeypatch.setattr(server, "CANONICAL", "urbanhealth.in")
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: called.append(a))
    server._indexnow_ping()
    assert called == []
