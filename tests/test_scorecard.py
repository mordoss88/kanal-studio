"""Offline tests for the scorecard (autopilot/scorecard.py)."""
import datetime as dt

import _env  # noqa: F401
from autopilot import scorecard as sc

NOW = dt.datetime(2027, 1, 1, 12, 0, tzinfo=dt.timezone.utc)


def test_tags_from_titles():
    t = sc.guess_tags({"id": "polj-imt-vs-rak-4", "profile": "poljoprivreda", "length_s": 48,
                       "title": "IMT vs Rakovica · Epizoda 4: vuča (revanš)"})
    assert (t["theme"], t["style"], t["format"], t["length"], t["machines"]) == \
        ("machines", "3d-real", "battle+sequel", "40-60s", "ex-yu")
    t = sc.guess_tags({"id": "polj-pepeo-basta", "profile": "poljoprivreda", "title": "Pepeo iz peći nije smeće"})
    assert (t["theme"], t["format"], t["style"]) == ("farm-tip", "tip-myth", "ai-photos-voice")
    t = sc.guess_tags({"id": "ist-orgije-1", "profile": "istorija", "title": "Petar Živković: vojska u bici, on na orgijama"})
    assert t["theme"] == "history-scandal"
    t = sc.guess_tags({"id": "ist-kuga", "profile": "istorija", "title": "Iriška kuga i Zemunski kontumac"})
    assert t["theme"] == "history-quiet"
    # a hand-set tag wins over the guess
    t = sc.guess_tags({"id": "jl-x", "profile": "jugolab", "title": "Nešto", "score_tags": {"style": "cel-shade-3d"}})
    assert t["style"] == "cel-shade-3d"


def test_views_at_age_interpolates():
    curve = [[10, 100], [40, 400], [60, 600]]
    assert sc.at_age(curve, 48) == 480
    assert sc.at_age([[80, 900]], 48) is None        # curve starts too late


def test_fit_learns_a_tag_effect():
    samples = [(["channel=p", "style=3d"], 1.0)] * 6 + [(["channel=p", "style=photo"], -1.0)] * 6
    model = sc.fit(samples, lam=0.5)
    hi, _ = sc.predict(model, "p", {"style": "3d"})
    lo, _ = sc.predict(model, "p", {"style": "photo"})
    assert hi > 2 and lo < 0.5
    assert sc.grade(hi) == "A" and sc.grade(lo) == "D"


def _stats():
    def post(pid, vid, views, days):
        return {"id": pid, "vid": vid, "caption": vid, "views": views,
                "at": (NOW - dt.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S+0000")}
    fb = [post(f"t{i}", f"polj-tip-{i}", 2_000 + i, 10 + i) for i in range(5)]
    fb += [post(f"m{i}", f"polj-imt-3d-{i}", 60_000 + i, 10 + i) for i in range(5)]
    return {"channels": {"poljoprivreda": {"facebook": fb}}}


def _videos():
    v = {f"polj-tip-{i}": {"id": f"polj-tip-{i}", "profile": "poljoprivreda", "title": "Pepeo u bašti",
                           "status": "posted"} for i in range(5)}
    v.update({f"polj-imt-3d-{i}": {"id": f"polj-imt-3d-{i}", "profile": "poljoprivreda",
                                   "title": "IMT 539 – kako radi (3D)", "status": "posted"} for i in range(5)})
    v["polj-new-3d"] = {"id": "polj-new-3d", "profile": "poljoprivreda", "title": "IMT 558 – kako radi (3D)",
                        "status": "scheduled", "scheduled": "2027-01-03 16:00 CET", "autopilot_platforms": ["facebook"]}
    v["polj-new-tip"] = {"id": "polj-new-tip", "profile": "poljoprivreda", "title": "Kajsiju ne orezuj zimi",
                         "status": "scheduled", "scheduled": "2027-01-03 19:30 CET", "autopilot_platforms": ["facebook"]}
    return v


def test_build_ranks_queue_and_freezes_first_guess():
    rep, log = sc.build(_stats(), {"videos": {}}, vids=_videos(), now=NOW)
    q = {x["id"]: x for x in rep["queue"]}
    assert q["polj-new-3d"]["x"] > q["polj-new-tip"]["x"]
    assert q["polj-new-3d"]["grade"] in "AB" and q["polj-new-tip"]["grade"] == "D"
    first = log["videos"]["polj-new-3d"]["predicted_x"]
    # the frozen guess does not move when the model is run again later
    rep2, log2 = sc.build(_stats(), {"videos": {}}, vids=_videos(), log=log, now=NOW + dt.timedelta(days=1))
    assert log2["videos"]["polj-new-3d"]["predicted_x"] == first
    works = {(r["group"], r["tag"]): r for r in rep["what_works"]}
    assert works[("style", "3d-real")]["verdict"] == "works"
    assert works[("theme", "farm-tip")]["verdict"] == "weak"


def test_truth_is_written_after_7_days():
    vids = _videos()
    _, log = sc.build(_stats(), {"videos": {}}, vids=vids, now=NOW)
    # the new 3D video goes live and does 3x normal; check 8 days later
    later = NOW + dt.timedelta(days=9)
    stats = _stats()
    stats["channels"]["poljoprivreda"]["facebook"].append(
        {"id": "n1", "vid": "polj-new-3d", "caption": "x", "views": 90_000,
         "at": (NOW + dt.timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S+0000")})
    vids["polj-new-3d"]["status"] = "posted"
    rep, log = sc.build(stats, {"videos": {}}, vids=vids, log=log, now=later)
    e = log["videos"]["polj-new-3d"]
    assert e["actual_views_7d"] == 90_000 and e["actual_x"] > 1
    assert rep["weeks"][e["week"]]["videos"] == 1


def test_spearman():
    assert sc.spearman([1, 2, 3, 4], [10, 20, 30, 40]) == 1.0
    assert sc.spearman([1, 2, 3, 4], [4, 3, 2, 1]) == -1.0


def test_idea_and_worldwide_proof_move_the_score():
    vids = _videos()
    base = dict(vids["polj-new-3d"])
    rep, _ = sc.build(_stats(), {"videos": {}}, vids=vids, now=NOW)
    plain = {q["id"]: q for q in rep["queue"]}["polj-new-3d"]["x"]
    vids["polj-new-3d"] = dict(base, idea={"score": 5, "why": "viewers asked"},
                               **{"global": {"proof": "strong", "evidence": "1M+ abroad"}})
    rep, _ = sc.build(_stats(), {"videos": {}}, vids=vids, now=NOW)
    q = {q["id"]: q for q in rep["queue"]}["polj-new-3d"]
    assert q["idea"] == "5" and q["proof"] == "strong"
    assert q["x"] > plain
    vids["polj-new-3d"] = dict(base, idea=1, **{"global": {"proof": "past-peak"}})
    rep, _ = sc.build(_stats(), {"videos": {}}, vids=vids, now=NOW)
    assert {q["id"]: q for q in rep["queue"]}["polj-new-3d"]["x"] < plain
