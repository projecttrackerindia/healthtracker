"""Urgent words are caught in Tamil, Telugu and Hindi too, before any AI."""
from api import agent


def test_native_and_latin_urgent_words():
    for t in ["எனக்கு நெஞ்சு வலி இருக்கு", "నాకు ఛాతీ నొప్పి గా ఉంది", "मुझे सीने में दर्द है", "seene me dard ho raha hai",
              "amma ki spruha thappindi", "I have chest pain and I am sweating"]:
        assert agent.red(t), t


def test_ordinary_sentences_are_not_urgent():
    for t in ["remind amma at 8 pm", "నా థైరాయిడ్ రిపోర్ట్ వివరించు", "मेरी रिपोर्ट समझाओ", "என் ரிப்போர்ட் பற்றி சொல்லு", "sugar 118 today"]:
        assert not agent.red(t), t
        assert not agent.self_harm(t), t


def test_self_harm_native():
    assert agent.self_harm("ఆత్మహత్య ఆలోచనలు వస్తున్నాయి")
    assert agent.self_harm("मैं आत्महत्या के बारे में सोच रहा हूँ")
    out = agent.guard("ఆత్మహత్య ఆలోచనలు", {"answer": ""})
    assert out["urgent"] and "14416" in out["answer"]


def test_intent_route_urgent_in_telugu(client=None):
    import re
    assert agent.red("ఊపిరి ఆడటం లేదు")
