"""The clash check before a doctor signs. Run: python -m pytest -q tests/test_rxcheck.py"""
import os

os.environ["DATABASE_URL"] = "sqlite:///./data/test_rxcheck.db"
from api import models  # noqa: E402,F401
from api.db import Base, engine, session  # noqa: E402
from api.rxcheck import check  # noqa: E402

Base.metadata.create_all(engine)


def test_allergy_pair_and_duplicate():
    with session() as db:
        r = check(db, [{"name": "Telma 40"}, {"name": "Aldactone 25"}, {"name": "Augmentin 625"}, {"name": "Mox 500"}],
                  {"allergies": "Penicillin", "medicines": [{"name": "Warf 5"}]})
        kinds = sorted({w["kind"] for w in r["warnings"]})
        assert kinds == ["allergy", "duplicate", "pair"], r
        assert r["allergiesKnown"] and "allergies" in r["scope"]
        r = check(db, [{"name": "Brufen 400"}], {"medicines": [{"name": "Warf 5"}]})
        assert any("Bleeding" in w["text"] for w in r["warnings"])
        r = check(db, [{"name": "Glycomet 500 SR"}, {"name": "Atorva 10"}], None)
        assert r["warnings"] == [] and not r["allergiesKnown"]
