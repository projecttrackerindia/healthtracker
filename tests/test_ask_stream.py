"""Ask answers appear as they are written (7 Dec 2026): /ai/ask/stream sends the answer so far line by line, then the same
reply /ai/ask gives. Plain questions no longer wait for an AI type-check first."""
import json
import os
import uuid
from types import SimpleNamespace

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_ask_stream.db"

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
from api import agent  # noqa: E402
from api import ai as AI  # noqa: E402

H = {"x-tht": "1"}
REPLY = json.dumps({"answer": "Your HbA1c of 6.8% on 12 Jun 2026 is a little above the usual target. Take 500 mg metformin twice a day. "
                              "Keep a note of your morning sugars and discuss them with your doctor at the next visit.",
                    "sources": ["HbA1c 6.8% · 12 Jun 2026"], "actions": ["Record morning sugar for a week"], "urgent": False,
                    "focus": ["pancreas"], "commands": []})


def user():
    c = TestClient(server.app)
    c.__enter__()
    c.headers.update(H)
    u = uuid.uuid4().hex[:8]
    r = c.post("/api/v1/auth/signup/start", json={"name": "Test Person", "email": f"{u}@example.com", "phone": "9" + str(uuid.uuid4().int)[-9:].zfill(9),
                                                  "password": "Zq!8vB#2mLp@9xT", "terms": True})
    assert c.post("/api/v1/auth/signup/verify", json={"flow": r.json()["flow"], "code": r.json()["demo"]}).status_code == 200
    c.headers["X-DoKKo-Key"] = uuid.uuid4().hex
    c.post("/api/v1/hello", json={"name": "T", "members": 1})
    assert c.put("/api/v2/permissions", json={"items": {"ai_reports": True}, "via": "app"}).status_code == 200
    return c


def fake_stream(monkeypatch, text=REPLY, step=9):
    def gen(meter=None, **kw):
        for i in range(0, len(text), step):
            yield text[i:i + step]
        if meter is not None:
            meter["in"], meter["out"] = 1200, 180
    monkeypatch.setattr(AI, "create_stream", gen)
    monkeypatch.setenv("GEMINI_API_KEY", "test")


def lines(r):
    return [json.loads(x) for x in r.text.splitlines() if x.strip()]


def test_answer_streams_then_matches_the_one_piece_reply(monkeypatch):
    fake_stream(monkeypatch)
    c = user()
    r = c.post("/api/v1/ai/ask/stream", json={"question": "Is my sugar okay?", "context": {}})
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/x-ndjson")
    out = lines(r)
    deltas, done = [x for x in out if x["t"] == "delta"], out[-1]
    assert len(deltas) >= 3 and done["t"] == "done"
    assert all(b["answer"].startswith(a["answer"]) for a, b in zip(deltas, deltas[1:]))      # it only ever extends
    assert done["sources"] == ["HbA1c 6.8% · 12 Jun 2026"] and done["focus"] == ["pancreas"] and done["quota"]["used"] >= 1
    # a dose sentence is never shown, not even half-written
    assert all("500 mg" not in d["answer"] and "metformin twice" not in d["answer"] for d in deltas)
    assert "500 mg" not in done["answer"] and "ask your doctor or pharmacist" in done["answer"]


def test_emergency_is_answered_whole_with_the_emergency_line_first(monkeypatch):
    fake_stream(monkeypatch)
    monkeypatch.setattr(AI, "create", lambda **kw: SimpleNamespace(content=[SimpleNamespace(type="text", text=REPLY)]))
    c = user()
    out = lines(c.post("/api/v1/ai/ask/stream", json={"question": "my father has chest pain and is sweating", "context": {}}))
    assert len(out) == 1 and out[0]["t"] == "done" and out[0]["urgent"] and out[0]["answer"].startswith(agent.EMERGENCY)
    assert "HbA1c" in out[0]["answer"] and out[0]["quota"]["used"] >= 1


def test_emergency_line_survives_an_assistant_failure(monkeypatch):
    fake_stream(monkeypatch)

    def down(**kw):
        raise RuntimeError("provider down")
    monkeypatch.setattr(AI, "create", down)
    c = user()
    for path in ("/api/v1/ai/ask/stream", "/api/v1/ai/ask"):
        r = c.post(path, json={"question": "my father has chest pain and is sweating", "context": {}})
        assert r.status_code == 200
        body = lines(r)[0] if path.endswith("stream") else r.json()
        assert body["urgent"] and body["answer"].startswith(agent.EMERGENCY)


def test_the_stream_is_never_gzipped(monkeypatch):
    fake_stream(monkeypatch, text=json.dumps({"answer": "A long answer that keeps going. " * 60, "sources": []}))
    c = user()
    r = c.post("/api/v1/ai/ask/stream", json={"question": "Is my sugar okay?", "context": {}}, headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200 and "content-encoding" not in r.headers and len(r.content) > 1024
    assert r.headers.get("x-accel-buffering") == "no" and lines(r)[-1]["t"] == "done"


def test_checks_still_fail_as_plain_errors(monkeypatch):
    fake_stream(monkeypatch)
    c = user()
    c.put("/api/v2/permissions", json={"items": {"ai_reports": False}, "via": "app"})
    r = c.post("/api/v1/ai/ask/stream", json={"question": "Is my sugar okay?", "context": {}})
    assert r.status_code in (403, 428)


def test_a_failure_mid_answer_says_so(monkeypatch):
    def broken(meter=None, **kw):
        yield '{"answer": "Your sugar'
        raise RuntimeError("network")
    monkeypatch.setattr(AI, "create_stream", broken)
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    c = user()
    out = lines(c.post("/api/v1/ai/ask/stream", json={"question": "Is my sugar okay?", "context": {}}))
    assert out[-1]["t"] == "error"


def test_plain_questions_skip_the_ai_type_check(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    called = []
    monkeypatch.setattr(agent, "intent_ai", lambda *a, **k: called.append(a) or {"intent": "ask"})
    c = user()
    for q in ("Which tests are due this trimester?", "is my sugar okay", "என் சர்க்கரை எப்படி இருக்கிறது", "मेरा शुगर कैसा है"):
        assert c.post("/api/v1/ai/intent", json={"text": q}).json()["intent"] == "ask"
    assert called == []


def test_shown_text_only_ever_extends_and_never_shows_a_dose(monkeypatch):
    for answer in ("Rest well today. You can take 500 mg of paracetamol if the fever stays. Drink water through the day and sleep early.",
                   "Your HbA1c of 6.8% is a little high. Doctors often start people on 1.5 units per kg, but yours will decide. Walk daily.",
                   "Keep the sugar log. Take your readings to the next visit and ask whether the plan should change."):
        text = json.dumps({"answer": answer, "sources": [], "actions": []})
        monkeypatch.setattr(AI, "create_stream", lambda meter=None, _t=text, **kw: iter(_t))   # one character at a time
        got = list(agent.ask_stream("q", {}))
        deltas = [v for k, v in got if k == "delta"]
        assert deltas and all(b.startswith(a) for a, b in zip(deltas, deltas[1:])), deltas
        assert not any(agent.DOSE.search(d) or "500 mg" in d or "1.5 units" in d for d in deltas)
        assert got[-1][0] == "done" and not agent.DOSE.search(got[-1][1]["answer"])


def test_partial_answer_reads_unfinished_json():
    assert agent.partial_answer('{"answer": "Hello \\"there\\"\\nTwo') == 'Hello "there"\nTwo'
    assert agent.partial_answer('{"answer": "done", "sources": []}') == "done"
    assert agent.partial_answer('{"ans') is None


def test_app_streams_and_falls_back():
    uh = open("web/uh.html", encoding="utf-8").read()
    assert "async function APIStream(path,json,onPart)" in uh
    assert "APIStream('/api/v1/ai/ask/stream',payload,part)" in uh
    assert "e.status===404||e.status===405)return API('/api/v1/ai/ask'" in uh
