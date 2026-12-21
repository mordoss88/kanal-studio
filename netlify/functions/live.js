// Netlify Function "live" (+ the same code on Netlify's scheduler as "live-tick"), 2026-12-17.
// Dashboard numbers straight from the official APIs (YouTube Data API, Meta Graph, TikTok Display API),
// kept in Netlify Blobs (store "live", key "snapshot"), so the page gets fresh views/likes/followers in
// seconds instead of waiting for the GitHub stats run + redeploy. The full build (Planned, Top comments,
// breakouts, watch time) still comes from stats.yml; the page lays these numbers over it.
//
// GET  (page open, every 2 min while open): returns the snapshot, refreshing parts older than 3 min first.
// POST (↻ button): same, parts older than 45 s. Scheduled ("live-tick", every 10 min): parts older than 8 min.
// Each refresh stops waiting after DEADLINE (Netlify cuts plain functions at 10 s); slow parts keep their old numbers.
//
// Logins come from the blob "keys", written by stats.yml (autopilot/live_keys.py) with a TikTok access token
// that is still good for 18 h or more. This function never uses a TikTok refresh token (they rotate on every
// use and GitHub's secret must stay the only copy) and never writes anywhere but its own blob store.
// YouTube quota: every refresh costs 3 units per channel; live stats stop at YT_DAY_CAP units per Pacific
// day so uploads (1,600 units each) keep the rest of the 10,000.
const SITE_ID = "9782407f-a90a-4416-97a0-52d2cf7d31fc", STORE = "site:live";
const G = "https://graph.facebook.com/v27.0/", YT = "https://www.googleapis.com/youtube/v3/";
const TT = "https://open.tiktokapis.com/v2/";
const MIN = 60e3, DAY = 864e5;
const AGE = { open: 3 * MIN, button: 45e3, tick: 8 * MIN };
const YT_AGE = { open: 5 * MIN, button: 2 * MIN, tick: 20 * MIN };
const YT_UNITS = 3, YT_DAY_CAP = 1500;
const INSIGHT_DAYS = 7;          // per-post insight calls (views/reach/shares) only for posts this new
const DEADLINE = { open: 7e3, button: 7.5e3, tick: 22e3 };
const H = { "content-type": "application/json", "cache-control": "no-store", "access-control-allow-origin": "*" };
const res = (code, body) => ({ statusCode: code, headers: H, body: JSON.stringify(body) });

exports.handler = async (event) => {
  const scheduled = /next_run/.test(event.body || "");   // Netlify's scheduler posts {"next_run": ...}
  const mode = scheduled ? "tick" : event.httpMethod === "POST" ? "button" : "open";
  if (event.httpMethod === "OPTIONS") return res(204, {});
  const B = blobs(event);
  if (!B) return res(503, { state: "no_storage" });
  let snap, keys;
  try { [snap, keys] = await Promise.all([B.get("snapshot"), B.get("keys")]); }
  catch (e) { return res(502, { state: "error", detail: String(e.message || e).slice(0, 200) }); }
  snap = snap || { parts: {}, followers: {} };
  if (!keys || !keys.channels) return res(200, { state: "no_keys", ...view(snap) });
  prune(snap, keys);
  const now = Date.now(), jobs = plan(snap, keys, mode, now);
  if (!jobs.length) return res(200, { state: "fresh", ...view(snap) });
  await run(jobs, snap, now, DEADLINE[mode]);
  try { await B.set("snapshot", snap); } catch (e) { return res(200, { state: "unsaved", ...view(snap) }); }
  return res(200, { state: "updated", ...view(snap) });
};

// Drop parts and followers of channels or platforms that have no login in "keys" any more, e.g. the
// ex-Koma TikTok that shows inside poljoprivreda since 2026-12-21 ("kombend|tiktok" would come back as
// its own tab on the page otherwise).
function prune(snap, keys) {
  const has = (c, p) => { const k = keys.channels[c] || {}; return !!k[{ instagram: "ig", facebook: "fb", tiktok: "tt", youtube: "yt" }[p]]; };
  for (const key of Object.keys(snap.parts || {})) { const [c, p] = key.split("|"); if (!has(c, p)) delete snap.parts[key]; }
  for (const c of Object.keys(snap.followers || {})) {
    for (const p of Object.keys(snap.followers[c] || {})) if (!has(c, p)) delete snap.followers[c][p];
    if (!Object.keys(snap.followers[c]).length) delete snap.followers[c];
  }
}

// ---- what to refresh
function pacificDay(t) { return new Date(t).toLocaleDateString("en-CA", { timeZone: "America/Los_Angeles" }); }

function plan(snap, keys, mode, now) {
  const jobs = [], yt = snap.yt && snap.yt.day === pacificDay(now) ? snap.yt : (snap.yt = { day: pacificDay(now), used: 0 });
  const old = (key, max) => { const p = snap.parts[key]; return !p || now - Math.max(p.at || 0, p.tried || 0) > max; };
  for (const [c, k] of Object.entries(keys.channels)) {
    if (k.ig && old(c + "|instagram", AGE[mode])) jobs.push({ c, p: "instagram", run: () => ig(k.ig, now) });
    if (k.fb && old(c + "|facebook", AGE[mode])) jobs.push({ c, p: "facebook", run: () => fb(k.fb, now) });
    if (k.tt && old(c + "|tiktok", AGE[mode])) jobs.push({ c, p: "tiktok", run: () => tt(k.tt, now) });
    if (k.yt && keys.google && old(c + "|youtube", YT_AGE[mode]) && yt.used + YT_UNITS <= YT_DAY_CAP) {
      yt.used += YT_UNITS;
      jobs.push({ c, p: "youtube", run: () => ytube(k.yt, keys.google) });
    }
  }
  return jobs;
}

async function run(jobs, snap, now, deadline) {
  const done = {};
  const all = Promise.allSettled(jobs.map(async (j) => {
    try { done[j.c + "|" + j.p] = { ok: true, ...(await j.run()) }; }
    catch (e) { done[j.c + "|" + j.p] = { ok: false, err: String(e.message || e).slice(0, 200) }; }
  }));
  let timer;
  await Promise.race([all, new Promise((r) => { timer = setTimeout(r, deadline); })]);
  clearTimeout(timer);
  for (const j of jobs) {
    const key = j.c + "|" + j.p, r = done[key], prev = snap.parts[key] || {};
    if (!r) { snap.parts[key] = { ...prev, tried: now, err: "timed out" }; continue; }
    if (!r.ok) { snap.parts[key] = { ...prev, tried: now, err: r.err }; continue; }
    snap.parts[key] = { at: now, rows: r.rows };
    if (r.followers != null) (snap.followers[j.c] = snap.followers[j.c] || {})[j.p] = r.followers;
  }
}

function view(snap) {
  const parts = {}, errors = {};
  let at = 0;
  for (const [k, p] of Object.entries(snap.parts || {})) {
    if (p.rows) { parts[k] = { at: new Date(p.at).toISOString(), rows: p.rows }; at = Math.max(at, p.at); }
    if (p.err) errors[k] = p.err;
  }
  return { at: at ? new Date(at).toISOString() : null, parts, followers: snap.followers || {}, errors,
    yt_units_today: (snap.yt || {}).used || 0 };
}

// ---- HTTP helpers
const qs = (o) => new URLSearchParams(o).toString();
async function jget(url, opt = {}) {
  const r = await fetch(url, { ...opt, signal: AbortSignal.timeout(6500) });
  const d = await r.json().catch(() => ({}));
  const err = d.error && (d.error.message || d.error.code !== "ok" && d.error.code);
  if (!r.ok || err) throw new Error(`${new URL(url).hostname} ${r.status}: ${err || "error"}`.slice(0, 200));
  return d;
}
const cut = (t) => (t || "").slice(0, 300);
const fresh = (t, now) => t && now - Date.parse(t) < INSIGHT_DAYS * DAY;
const fbTime = (v) => !v ? null : /^\d+$/.test(String(v)) ? new Date(Number(v) * 1000).toISOString() : new Date(v).toISOString();

// ---- platforms (same fields as autopilot/stats.py, so the numbers match the full build)
async function ig(a, now) {
  const [d, me] = await Promise.all([
    jget(G + a.id + "/media?" + qs({ fields: "id,caption,timestamp,permalink,like_count,comments_count", limit: 25, access_token: a.token })),
    jget(G + a.id + "?" + qs({ fields: "followers_count", access_token: a.token })).catch(() => ({}))]);
  const rows = await Promise.all((d.data || []).map(async (m) => {
    const row = { id: m.id, caption: cut(m.caption), at: m.timestamp, url: m.permalink, likes: m.like_count, comments: m.comments_count };
    if (fresh(m.timestamp, now)) {
      try {
        const ins = await jget(G + m.id + "/insights?" + qs({ metric: "views,reach,shares,saved", access_token: a.token }));
        for (const x of ins.data || []) row[x.name] = ((x.values || [])[0] || {}).value;
      } catch (e) { /* likes and comments still count */ }
    }
    return row;
  }));
  return { rows, followers: me.followers_count };
}

async function fb(a, now) {
  const [d, me] = await Promise.all([
    jget(G + a.id + "/video_reels?" + qs({ limit: 25, access_token: a.token, fields: "id,description,created_time,published,scheduled_publish_time,"
      + "permalink_url,views,likes.summary(true).limit(0),comments.summary(true).limit(0)" })),
    jget(G + a.id + "?" + qs({ fields: "followers_count", access_token: a.token })).catch(() => ({}))]);
  const rows = await Promise.all((d.data || []).map(async (v) => {
    const slot = fbTime(v.scheduled_publish_time);
    const row = { id: v.id, caption: cut(v.description), at: slot || v.created_time, url: "https://facebook.com" + (v.permalink_url || ""),
      likes: ((v.likes || {}).summary || {}).total_count, comments: ((v.comments || {}).summary || {}).total_count };
    if (slot && v.published === false) row.publish_at = slot;
    // Views as the full build reads them (reel play count from video_insights), for recent reels only;
    // older reels keep the build's number, so the two sources never disagree on the same post.
    if (fresh(slot || v.created_time, now) && v.published !== false) {
      row.views = v.views;
      try {
        const ins = await jget(G + v.id + "/video_insights?" + qs({ access_token: a.token }));
        for (const x of ins.data || []) if (x.name === "blue_reels_play_count" || x.name === "fb_reels_total_plays") row.views = x.values[0].value;
      } catch (e) { /* field views stand */ }
    }
    return row;
  }));
  return { rows, followers: me.followers_count };
}

async function ytube(a, g) {
  const t = await jget("https://oauth2.googleapis.com/token", { method: "POST",
    headers: { "content-type": "application/x-www-form-urlencoded" },
    body: qs({ client_id: g.client_id, client_secret: g.client_secret, refresh_token: a.refresh_token, grant_type: "refresh_token" }) });
  const h = { headers: { authorization: "Bearer " + t.access_token } };
  const ch = await jget(YT + "channels?" + qs({ part: "contentDetails,statistics", mine: "true" }), h);
  const it = (ch.items || [])[0];
  if (!it) throw new Error("no YouTube channel");
  const st = it.statistics || {};
  const pl = await jget(YT + "playlistItems?" + qs({ part: "contentDetails", playlistId: it.contentDetails.relatedPlaylists.uploads, maxResults: 50 }), h);
  const ids = (pl.items || []).map((x) => x.contentDetails.videoId);
  const rows = [];
  if (ids.length) {
    const v = await jget(YT + "videos?" + qs({ part: "snippet,statistics,status", id: ids.join(",") }), h);
    for (const x of v.items || []) {
      const s = x.statistics || {};
      rows.push({ id: x.id, title: x.snippet.title, caption: cut(x.snippet.description), at: x.snippet.publishedAt,
        privacy: x.status.privacyStatus, publish_at: x.status.publishAt || null, url: "https://youtube.com/shorts/" + x.id,
        views: +(s.viewCount || 0), likes: +(s.likeCount || 0), comments: +(s.commentCount || 0) });
    }
  }
  return { rows, followers: st.hiddenSubscriberCount || st.subscriberCount == null ? null : +st.subscriberCount };
}

async function tt(a, now) {
  if (!a.token || (a.expires_at || 0) * 1000 < now + 60e3) throw new Error("TikTok login expired; the next stats run hands over a new one");
  const h = { authorization: "Bearer " + a.token };
  const [d, u] = await Promise.all([
    jget(TT + "video/list/?" + qs({ fields: "id,title,video_description,create_time,share_url,view_count,like_count,comment_count,share_count" }),
      { method: "POST", headers: { ...h, "content-type": "application/json" }, body: JSON.stringify({ max_count: 20 }) }),
    jget(TT + "user/info/?" + qs({ fields: "follower_count" }), { headers: h }).catch(() => ({}))]);
  const rows = ((d.data || {}).videos || []).map((v) => ({ id: String(v.id), caption: cut(v.video_description || v.title),
    at: v.create_time ? new Date(v.create_time * 1000).toISOString() : null, url: v.share_url,
    views: v.view_count, likes: v.like_count, comments: v.comment_count, shares: v.share_count }));
  return { rows, followers: (((u.data || {}).user) || {}).follower_count };
}

// ---- Netlify Blobs without the npm package (functions here ship as single files, no dependencies).
// Inside Netlify, the event carries an edge URL + token (what @netlify/blobs' connectLambda reads).
// Fallback: env NETLIFY_BLOBS_TOKEN (a Netlify personal access token) through the Blobs API.
function blobs(event) {
  const site = (event.headers || {})["x-nf-site-id"] || process.env.SITE_ID || SITE_ID;
  let ctx = null;
  try { if (event.blobs) ctx = JSON.parse(Buffer.from(event.blobs, "base64").toString("utf8")); } catch (e) { ctx = null; }
  if (ctx && ctx.url && ctx.token) {
    const u = (k) => `${ctx.url.replace(/\/$/, "")}/${site}/${STORE}/${k}`, auth = { authorization: "Bearer " + ctx.token };
    return {
      async get(k) { const r = await fetch(u(k), { headers: auth }); if (r.status === 404) return null;
        if (!r.ok) throw new Error("blobs get " + r.status); return r.json(); },
      async set(k, v) { const r = await fetch(u(k), { method: "PUT", body: JSON.stringify(v),
        headers: { ...auth, "cache-control": "max-age=0, stale-while-revalidate=60" } });
        if (!r.ok) throw new Error("blobs put " + r.status); },
    };
  }
  const tok = process.env.NETLIFY_BLOBS_TOKEN;
  if (!tok) return null;
  const api = (k) => `https://api.netlify.com/api/v1/blobs/${site}/${STORE}/${k}`;
  const signed = async (k, method) => {
    const r = await fetch(api(k), { method, headers: { authorization: "Bearer " + tok, accept: "application/json;type=signed-url" } });
    if (r.status === 404) return null;
    if (!r.ok) throw new Error("blobs api " + r.status);
    return (await r.json()).url;
  };
  return {
    async get(k) { const url = await signed(k, "GET"); if (!url) return null; const r = await fetch(url);
      if (r.status === 404) return null; if (!r.ok) throw new Error("blobs get " + r.status); return r.json(); },
    async set(k, v) { const url = await signed(k, "PUT"); const r = await fetch(url, { method: "PUT", body: JSON.stringify(v) });
      if (!r.ok) throw new Error("blobs put " + r.status); },
  };
}

exports._test = { plan, run, view, blobs, pacificDay, prune };
