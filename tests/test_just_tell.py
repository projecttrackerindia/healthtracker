"""Just tell us: one sentence becomes a draft card. Run: python -m pytest -q tests/test_just_tell.py"""
import os
import types
import uuid

os.environ.setdefault("OTP_DEMO", "1")
os.environ.setdefault("PWNED_CHECK", "0")
os.environ["DATABASE_URL"] = "sqlite:///./data/test_just_tell.db"

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
from api import agent  # noqa: E402
from api import ai as AI  # noqa: E402
from api.db import Base, engine  # noqa: E402

Base.metadata.create_all(engine)
H = {"x-tht": "1"}
P = [{"id": "p1", "name": "Karthik", "self": True}, {"id": "p2", "name": "Lakshmi (Amma)", "rel": "mother"},
     {"id": "p3", "name": "Narayanan", "rel": "father"}, {"id": "p4", "name": "Priya", "rel": "wife"}]


def test_the_usual_sentences_are_read_without_ai():
    r = agent.parse_local("Amma-ku Telma 40 daily morning, food-ku munnadi", P, "p1")
    assert r["intent"] == "add_medicine" and r["person"] == "p2" and r["med"] == {"name": "Telma 40", "times": ["08:00"], "food": "Before food"}
    r = agent.parse_local("Appa takes Glycomet GP 1 twice daily after food", P, "p1")
    assert r["person"] == "p3" and r["med"]["name"] == "Glycomet GP 1" and r["med"]["times"] == ["08:00", "20:00"] and r["med"]["food"] == "After food"
    r = agent.parse_local("I started Metformin 500 mg at 9 pm", P, "p2")
    assert r["person"] == "p1" and r["med"] == {"name": "Metformin 500 mg", "times": ["21:00"], "food": ""} and r["unsure"] == []
    r = agent.parse_local("Priya ku Thyronorm 50 mcg kaalai empty stomach", P, "p1")
    assert r["person"] == "p4" and r["med"]["name"] == "Thyronorm 50 mcg" and r["med"]["food"] == "Before food"
    assert agent.parse_local("add Ecosprin 75", P, "p1")["unsure"] == ["when"]      # no time said: the card asks


def test_questions_and_other_talk_are_never_turned_into_a_medicine():
    for q in ["Can I take Telma 40 before food?", "Show Appa's last sugar report", "Did Amma take her tablets today?", "Amma is 66 years old",
              "Book Dr Anand tomorrow at 6 pm", "Token 14 for amma", "Dolo 650 for fever", "what is HbA1c 7.4", "Appa sugar 118 this morning", "Amma BP 140 today morning", "paid 486 for tablets"]:
        assert agent.parse_local(q, P, "p1")["intent"] != "add_medicine", q
    assert agent.parse_local("I took my tablet", P, "p1") == {"intent": "taken", "person": "p1", "by": "words"}
    # a relation nobody in the family matches: the app must ask who, not guess
    r = agent.parse_local("my son takes Calpol 250 at night", P, "p1")
    assert r["intent"] == "add_medicine" and r["person"] == "p1" and "person" in r["unsure"]


def test_the_route_answers_urgent_words_first_and_saves_nothing():
    c = TestClient(server.app)
    r = c.post("/api/v1/ai/intent", json={"text": "Appa-ku chest pain, sweating a lot", "people": P, "person": "p1"}, headers=H)
    assert r.status_code == 200 and r.json()["intent"] == "urgent" and "112" in r.json()["message"]
    r = c.post("/api/v1/ai/intent", json={"text": "Amma takes Telma 40 every morning", "people": P, "person": "p1"}, headers=H).json()
    assert r["intent"] == "add_medicine" and r["person"] == "p2" and r["heard"].startswith("Amma takes") and r["by"] == "words"
    assert c.post("/api/v1/ai/intent", json={"text": "", "people": P}, headers=H).status_code == 400
    # with no AI set up, an unreadable sentence simply becomes a question
    assert c.post("/api/v1/ai/intent", json={"text": "what should we ask the doctor", "people": P}, headers=H).json()["intent"] == "ask"


def test_the_assistant_cannot_invent_a_medicine_name(monkeypatch):
    def fake(payload):
        def create(**kw):
            return types.SimpleNamespace(content=[types.SimpleNamespace(type="text", text=payload)])
        return create
    monkeypatch.setattr(AI, "create", fake('{"intent":"add_medicine","person":"Amma","name":"Amlodipine","strength":"5 mg","times":["08:00"],"food":"","unsure":[]}'))
    assert agent.intent_ai("amma has to have that bp tablet in the morning", P, "p1") == {"intent": "ask"}       # name was not in the sentence
    monkeypatch.setattr(AI, "create", fake('{"intent":"add_medicine","person":"Amma","name":"telma","strength":"80 mg","times":["8 am"],"food":"Before food","unsure":[]}'))
    r = agent.intent_ai("amma ki telma tablet subah khaali pet deni hai", P, "p1")
    assert r["intent"] == "add_medicine" and r["person"] == "p2" and r["med"]["name"] == "telma" and r["med"]["food"] == "Before food"
    assert "strength" in r["unsure"] and "when" in r["unsure"]      # 80 mg and "8 am" were not usable: the card asks for them
