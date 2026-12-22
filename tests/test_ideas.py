"""Offline tests for the idea queue (autopilot/ideas.py)."""
import datetime as dt

import _env  # noqa: F401
from autopilot import ideas

NOW = dt.datetime(2026, 12, 20, 21, 0, tzinfo=dt.timezone.utc)


def test_machine_names_from_real_comments():
    assert ideas.machines("Može rakovica 60 protiv 55i8") == ["Rakovica 60", "IMT 558"]
    assert ideas.machines("imt577 i rakovica 65") == ["IMT 577", "Rakovica 65"]
    assert ideas.machines("Ursus 360 nek dodje 558") == ["Ursus C-360", "IMT 558"]
    assert ideas.machines("moze do 5000€ za 539") == ["IMT 539"]          # prices are not models
    assert ideas.machines("gledam tv svaki dan") == []                       # tv alone is television


def test_pairs_need_a_compare_word():
    assert ideas.pair("Može rakovica 60 protiv 55i8") == ["IMT 558", "Rakovica 60"]
    assert ideas.pair("IMT 560 vs Rakovica a ne ovo") == ["IMT 560", "Rakovica 65"]   # series default
    assert ideas.pair("imt577 i rakovica 65") == ["IMT 577", "Rakovica 65"]
    assert ideas.pair("to nije 539 to je Tafe 42 sa nalepnicom od IMT, Made in Yugoslavia") is None


def _stats():
    def post(pid, cap, views, days=3):
        return {"id": pid, "caption": cap, "views": views, "at": (NOW - dt.timedelta(days=days)).isoformat()}
    return {"channels": {"poljoprivreda": {"facebook": [
        post("m1", "IMT 560 protiv Rakovice 65: ko je jači?", 300_000),
        post("a1", "Kako da sačuvate akumulator zimi", 3_000), post("a2", "Saveti za setvu", 5_000)]}},
        "top_comments": {"items": [
            {"c": "poljoprivreda", "p": "instagram", "text": "Može rakovica 60 protiv 55i8", "likes": 54},
            {"c": "poljoprivreda", "p": "facebook", "text": "Imt 560 i rakovica 65", "likes": 5},
            {"c": "istorija", "p": "facebook", "text": "IMT 558 vs Rakovica 60", "likes": 99}]}}


def test_build_ranks_and_marks_made_and_missing_models(monkeypatch):
    monkeypatch.setattr(ideas, "MODELS", {k: v for k, v in ideas.MODELS.items() if k != "IMT 558"})  # keep a missing model
    videos = [{"id": "koma-imt-vs-rak-3", "title": "IMT vs Rakovica · Epizoda 3",
               "caption": "x\nIMT 560 protiv Rakovice 65: isto srce", "status": "posted"}]
    rep = ideas.build(_stats(), videos, {}, None, now=NOW)
    by = {i["id"]: i for i in rep["ideas"]}
    top = rep["ideas"][0]
    assert top["machines"] == ["IMT 558", "Rakovica 60"] and top["comments"] == 1   # istorija comment ignored
    assert top["need_model"] == ["IMT 558"] and not top["ready"]
    assert by["matchup-imt560-rakovica65"]["status"] == "made"
    assert rep["formats"]["matchup"]["x"] > rep["formats"]["advice"]["x"]
    assert rep["models_wanted"] == {"IMT 558": top["score"]}


def test_status_survives_rebuild():
    rep = ideas.build(_stats(), [], {}, None, now=NOW)
    rep["ideas"][0]["status"] = "skipped"
    again = ideas.build(_stats(), [], {}, rep, now=NOW)
    assert {i["id"]: i["status"] for i in again["ideas"]}[rep["ideas"][0]["id"]] == "skipped"
