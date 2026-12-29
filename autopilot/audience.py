"""Audience tab on the dashboard (2026-12-29, Milos asked): countries, cities, age and gender per account.

What the official APIs give (checked 2026-12-29), always totals, never a named person:
- Instagram: followers by country, city, age, gender (follower_demographics; needs instagram_manage_insights
  and 100+ followers; only the top 45 of each list come back).
- Facebook: followers by country and city (page_follows_country / page_follows_city; needs read_insights and
  100+ followers). Meta's API has no age or gender for Pages (its own site shows them).
- YouTube: viewers of the last 90 days: views by country and city, age and gender in percent. Needs the
  YouTube Analytics API switched on in the Google Cloud project.
- TikTok: nothing with our login; it is only in the TikTok app.

out["audience"] = [{c, p, base: "followers"|"viewers", at, country, city, age, gender} or {c, p, why}]
each list = [[label, percent], ...] biggest first (age: youngest first)
why = "small" | "permission" | "api_off" | "error"; a row can hold both: last good lists + why it wasn't renewed
"""
from datetime import date, datetime, timedelta, timezone

import requests

from . import store

G = "https://graph.facebook.com/v27.0/"
YTA = "https://youtubeanalytics.googleapis.com/v2/reports"
KEEP_HOURS = 12     # these numbers move slowly (Meta updates them about once a day)
MIN_FOLLOWERS = 100
DAYS, TOP = 90, 15
GENDER = {"F": "Women", "M": "Men", "U": "Not given", "female": "Women", "male": "Men", "user_specified": "Other",
          "genderUserSpecified": "Other"}


class Refused(Exception):
    """An API said no; .why is the reason shown on the page (never the API's own text)."""
    def __init__(self, why, detail=""):
        super().__init__(detail or why)
        self.why = why


def share(pairs, total=None, top=TOP):
    """[(label, count)] -> [[label, percent]], biggest first. total: everybody, when pairs is only a top list."""
    pairs = sorted(((k, v) for k, v in pairs if k and v), key=lambda x: (-x[1], str(x[0])))
    total = max(total or 0, sum(v for _, v in pairs))
    return [[k, round(100 * v / total, 1)] for k, v in pairs[:top]] if total else []


def _meta(path, token, **params):
    r = requests.get(G + path, params={**params, "access_token": token}, timeout=30)
    d = r.json()
    e = d.get("error")
    if e:
        why = "permission" if e.get("code") == 10 or 200 <= (e.get("code") or 0) <= 299 else "error"
        raise Refused(why, f"{e.get('code')} {(e.get('message') or '')[:120]}")
    return d.get("data") or []


def instagram(a):
    got = {}
    for b in ("country", "city", "age", "gender"):
        data = _meta(a["ig_user_id"] + "/insights", a["page_token"], metric="follower_demographics", period="lifetime",
                     timeframe="this_month", metric_type="total_value", breakdown=b)
        rows = [r for x in data for bd in (x.get("total_value") or {}).get("breakdowns") or [] for r in bd.get("results") or []]
        got[b] = [(r["dimension_values"][-1], r.get("value") or 0) for r in rows]
    total = sum(v for _, v in got["country"])
    return {"base": "followers", "country": share(got["country"]), "city": share(got["city"], total),
            "age": sorted(share(got["age"])), "gender": share((GENDER.get(k, k), v) for k, v in got["gender"])}


def facebook(a):
    got = {}
    for b in ("country", "city"):
        data = _meta(a["page_id"] + "/insights", a["page_token"], metric=f"page_follows_{b}", period="day")
        vals = [v["value"] for x in data for v in x.get("values") or [] if isinstance(v.get("value"), dict) and v["value"]]
        got[b] = list(vals[-1].items()) if vals else []     # the newest day that has numbers
    return {"base": "followers", "country": share(got["country"]),
            "city": share(got["city"], sum(v for _, v in got["country"])), "age": [], "gender": []}


def _yt(token, **params):
    r = requests.get(YTA, params={"ids": "channel==MINE", "startDate": (date.today() - timedelta(days=DAYS)).isoformat(),
                                  "endDate": date.today().isoformat(), **params},
                     headers={"Authorization": f"Bearer {token}"}, timeout=30)
    d = r.json()
    if "error" in d:
        msg = d["error"].get("message") or ""
        why = "api_off" if "has not been used" in msg or "is disabled" in msg else "permission" if r.status_code in (401, 403) else "error"
        raise Refused(why, f"{r.status_code} {msg[:120]}")
    return d.get("rows") or []


def youtube(token):
    country = _yt(token, dimensions="country", metrics="views", sort="-views")
    city = _yt(token, dimensions="city", metrics="views", sort="-views", maxResults=TOP)
    age = _yt(token, dimensions="ageGroup", metrics="viewerPercentage")
    gender = _yt(token, dimensions="gender", metrics="viewerPercentage")
    return {"base": "viewers", "country": share(country), "city": share(city, sum(v for _, v in country)),
            "age": sorted(share((k.replace("age", "", 1).replace("65-", "65+"), v) for k, v in age)),
            "gender": share((GENDER.get(k, k), v) for k, v in gender)}


def _readers():
    """(shown channel, platform, reader) for every login that can answer."""
    from .publishers import youtube as yt
    for name in store.channels():
        c, ig = store.shown_as(name), store.account(f"meta:{name}")
        if ig and ig.get("ig_user_id"):
            yield c, "instagram", lambda ig=ig: instagram(ig)
        fb = store.meta_account(name, "facebook") if ig else None
        if fb and fb.get("page_id"):
            yield c, "facebook", lambda fb=fb: facebook(fb)
        if store.account(f"youtube:{name}"):
            yield c, "youtube", lambda name=name: youtube(yt._access_token(name)[0])


def build(out, prev=None, now=None, readers=None):
    """The rows for stats.json; last run's lists are reused while fresh and kept when an API fails."""
    now = now or datetime.now(timezone.utc)
    old, rows = {(r["c"], r["p"]): r for r in prev or []}, []
    for c, p, read in readers if readers is not None else _readers():
        was = old.get((c, p)) or {}
        if was.get("at") and not was.get("why") and now - datetime.fromisoformat(was["at"]) < timedelta(hours=KEEP_HOURS):
            rows.append(was)
            continue
        fol = ((out.get("followers") or {}).get(c) or {}).get(p)
        if p != "youtube" and fol is not None and fol < MIN_FOLLOWERS:
            rows.append({"c": c, "p": p, "why": "small"})
            continue
        try:
            got = read()
            if not got["country"]:
                raise Refused("small", "no numbers came back")
            rows.append({"c": c, "p": p, "at": now.isoformat(timespec="minutes"), **got})
        except Exception as e:  # noqa: BLE001  one account must not hide the others
            why = getattr(e, "why", "error")
            # only our own Refused text is printed: a request error's text can hold the token in its URL
            print(f"Audience {c}/{p}: {why}", e if isinstance(e, Refused) else type(e).__name__)
            rows.append({**was, "c": c, "p": p, "why": why})
    return rows
