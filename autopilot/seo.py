"""Search-phrase helper (Milos 2026-12-09): TikTok/YouTube/Google search brings free views.

Free and token-free: asks the public search-autocomplete endpoints (Google, YouTube, Bing,
DuckDuckGo) what people really type after a topic, ranks the phrases, and checks that a video's
caption first line, on-screen hook and voiceover use them. TikTok's own suggest endpoint needs a
signed web session, so YouTube + Google autocomplete stand in for it (same audience words).

  python3 -m autopilot seo suggest "imt traktor" [--lang sr] [--expand]
  python3 -m autopilot seo brief VIDEO_ID "imt traktor" [--lang sr]   # saves video["seo"]
  python3 -m autopilot seo check VIDEO_ID [--script path/to/script.json]
"""
import json
import re
import string
import unicodedata

import requests

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}
MAX_TAGS = 5
_SR = str.maketrans({"š": "s", "č": "c", "ć": "c", "ž": "z", "đ": "dj", "Š": "s", "Č": "c",
                     "Ć": "c", "Ž": "z", "Đ": "dj"})


def norm(text):
    """Lowercase, no diacritics, Serbian Cyrillic -> Latin, single spaces: for matching only."""
    text = text.translate(_SR).lower()
    cyr = {"а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "ђ": "dj", "е": "e", "ж": "z", "з": "z",
           "и": "i", "ј": "j", "к": "k", "л": "l", "љ": "lj", "м": "m", "н": "n", "њ": "nj", "о": "o",
           "п": "p", "р": "r", "с": "s", "т": "t", "ћ": "c", "у": "u", "ф": "f", "х": "h", "ц": "c",
           "ч": "c", "џ": "dz", "ш": "s"}
    text = "".join(cyr.get(ch, ch) for ch in text)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9#]+", " ", text).strip()


def _stem(w):
    return w[:5]   # crude Serbian stemming: traktor/traktori/traktora share "trakt"


def _get(url, params):
    try:
        r = requests.get(url, params=params, headers=UA, timeout=12)
        r.raise_for_status()
        return r.json()
    except Exception:
        return None


def _google(q, lang, ds=None):
    p = {"client": "firefox", "hl": lang, "q": q}
    if ds:
        p["ds"] = ds
    d = _get("https://suggestqueries.google.com/complete/search", p)
    return list(d[1]) if d and len(d) > 1 else []


def _bing(q, lang):
    d = _get("https://api.bing.com/osjson.aspx", {"query": q, "mkt": lang})
    return list(d[1]) if d and len(d) > 1 else []


def _ddg(q, lang):
    d = _get("https://duckduckgo.com/ac/", {"q": q, "type": "list"})
    return list(d[1]) if d and len(d) > 1 else []


SOURCES = {"youtube": lambda q, l: _google(q, l, "yt"), "google": _google, "bing": _bing, "ddg": _ddg}


def suggest(seed, lang="sr", expand=False, fetch=None):
    """Ranked real search phrases for a topic. fetch(source, query, lang) is injectable for tests.
    expand=True also tries 'seed a'..'seed z' for long-tail ideas (26 extra calls per source)."""
    fetch = fetch or (lambda s, q, l: SOURCES[s](q, l))
    queries = [seed] + ([f"{seed} {c}" for c in string.ascii_lowercase] if expand else [])
    seed_tokens = {_stem(w) for w in norm(seed).split()}
    need = len(seed_tokens) if len(seed_tokens) <= 2 else len(seed_tokens) - 1
    score, shown = {}, {}
    for q in queries:
        for src in SOURCES:
            for pos, phrase in enumerate(fetch(src, q, lang) or []):
                key = norm(phrase)
                if not key or len(seed_tokens & {_stem(w) for w in key.split()}) < need:
                    continue   # off-topic suggestion
                shown.setdefault(key, phrase.strip())
                bonus = 1.0 if q == seed else 0.4   # expansion hits count less than direct ones
                score[key] = score.get(key, 0) + bonus * (1 + 1 / (1 + pos))
    ranked = sorted(score, key=lambda k: (-score[k], len(k)))
    return [{"phrase": shown[k], "score": round(score[k], 2)} for k in ranked]


def phrase_in(text, phrases):
    """Phrases whose every word (stem-matched, accent-insensitive, any order) appears in text."""
    stems = {_stem(w) for w in norm(text).split()}
    return [p for p in phrases if all(_stem(w) in stems for w in norm(p).split())]


def hashtags(caption):
    return re.findall(r"#\w+", caption)


def check(caption, phrases, hook="", voice="", max_tags=MAX_TAGS):
    """Lint one video. Returns {"ok": bool, "problems": [...], "matched": {...}}."""
    problems, matched = [], {}
    if not phrases:
        return {"ok": False, "problems": ["no search phrases saved: run `seo brief VIDEO_ID \"topic\"`"],
                "matched": {}}
    first = next((ln for ln in caption.splitlines() if ln.strip()), "")
    first_plain = re.sub(r"#\w+", "", first)
    matched["caption_first_line"] = phrase_in(first_plain, phrases)
    if not matched["caption_first_line"]:
        problems.append("caption first line has none of the search phrases")
    if hook:
        matched["hook"] = phrase_in(hook, phrases)
        if not matched["hook"]:
            problems.append("on-screen hook has none of the search phrases")
    if voice:
        matched["voiceover"] = phrase_in(voice, phrases)
        if not matched["voiceover"]:
            problems.append("voiceover has none of the search phrases")
    tags = hashtags(caption)
    if len(tags) > max_tags:
        problems.append(f"{len(tags)} hashtags, max {max_tags} (TikTok)")
    return {"ok": not problems, "problems": problems, "matched": matched}


def script_texts(script):
    """Pull (hook, voiceover) from a render script.json. Handles the shapes used so far:
    "hook"/"hooks" (+ optional "CHOSEN ..." marker) and scenes/shots with line/voice/narration."""
    if isinstance(script, str):
        script = json.load(open(script, encoding="utf-8"))
    d = script if isinstance(script, dict) else {"shots": script}
    hook = d.get("hook") or ""
    hooks = d.get("hooks") or []
    if not hook and hooks:
        chosen = [h for h in hooks if str(h).upper().startswith("CHOSEN")]
        hook = re.sub(r"^CHOSEN\s*[^:]*:\s*", "", str(chosen[0] if chosen else hooks[0]))
    voices = []
    for s in d.get("scenes") or d.get("shots") or d.get("episodes") or []:
        if isinstance(s, dict):
            for k in ("line", "voice", "narration", "vo", "speech", "text"):
                if isinstance(s.get(k), str) and s[k].strip():
                    voices.append(s[k])
                    break
    voice = " ".join(voices) or str(d.get("voice") or d.get("narration") or "")
    if not hook and voices:
        hook = voices[0]
    return hook, voice
