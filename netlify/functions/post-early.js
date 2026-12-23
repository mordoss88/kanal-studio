// Netlify Function "early-tick": start the GitHub "post" workflow in TikTok-early mode (inbox ~60-90 min before a slot).
const MODE = "early";
// Needs GITHUB_DISPATCH_TOKEN (Actions read/write). Same file as post-run.js / post-early.js except MODE.
//
// Since 2026-12-15 it starts a run only when something is due (growth plan: "anything due?" check):
// - due.json (written hourly by publish_stats from data/videos, see autopilot/due.py) lists queued
//   Actions slots. post: a slot 0-20 min ago (two tries), or 20 min - 6 h ago once an hour (retry).
//   early: a slot that still needs TikTok 60-90 min ahead (tiktok_early sends within 90 min).
// - If due.json is missing, older than 3 h, or main changed after it was made (a fresh handoff),
//   it falls back to the fixed Belgrade slot times below, worked out in Belgrade time (DST-safe).
// Skips if a post run is already going or started in the last 3 minutes.
const REPO = "mordoss88/kanal-studio", WF = "post.yml", COOLDOWN = 3 * 60e3;
const SITE = (process.env.URL || "https://autopilot-istorija.netlify.app") + "/" + (process.env.STATS_PATH || "stats-x7k2");
const POST_SLOTS = ["08:00", "11:00", "12:00", "13:00", "15:00", "15:30", "16:00", "17:00", "18:00", "18:30", "19:00", "19:30", "20:00"];  // Belgrade
const EARLY_TIMES = ["14:15", "14:45", "18:15", "18:45"];  // Belgrade: before Kiki Tells 15:30 and Istorija 20:00
const MIN = 60e3, STALE = 3 * 60 * MIN;
const H = { "content-type": "application/json", "cache-control": "no-store" };
const res = (code, body) => ({ statusCode: code, headers: H, body: JSON.stringify(body) });

function belgradeMinutes(now) {
  const p = new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Belgrade", hour: "2-digit", minute: "2-digit", hourCycle: "h23" })
    .formatToParts(now);
  return +p.find(x => x.type === "hour").value * 60 + +p.find(x => x.type === "minute").value;
}
const hm = t => +t.slice(0, 2) * 60 + +t.slice(3);

// -> reason string when a run should start, else "". due = parsed due.json or null, lastCommit = ms or null.
function decide(mode, now, due, lastCommit) {
  const t = now.getTime();
  const fresh = due && Array.isArray(due.slots) && t - Date.parse(due.generated) < STALE
    && !(lastCommit && lastCommit > Date.parse(due.generated));
  if (fresh) {
    for (const s of due.slots) {
      const ago = (t - Date.parse(s.at)) / MIN;
      if (mode === "early") { if (s.tiktok && ago >= -90 && ago < -60) return "early " + s.id; continue; }
      if (!s.post) continue;
      if (ago >= 0 && ago < 20) return "slot " + s.id;
      if (ago >= 20 && ago < 360 && now.getUTCMinutes() < 15) return "retry " + s.id;
    }
    return "";
  }
  const m = belgradeMinutes(now);
  const hit = (mode === "early" ? EARLY_TIMES : POST_SLOTS).find(x => { const d = m - hm(x); return d >= 0 && d < (mode === "early" ? 15 : 20); });
  return hit ? "fallback " + hit : "";
}

exports.handler = async () => {
  const tok = process.env.GITHUB_DISPATCH_TOKEN;
  if (!tok) return res(503, { state: "not_set_up" });
  const gh = (p, o = {}) => fetch("https://api.github.com/repos/" + REPO + p, {
    ...o, headers: { authorization: "Bearer " + tok, accept: "application/vnd.github+json",
      "x-github-api-version": "2022-11-28", "user-agent": "kanal-studio-" + MODE + "-tick" } });
  let due = null, lastCommit = null;
  try { const r = await fetch(SITE + "/due.json", { headers: { "cache-control": "no-cache" } }); if (r.ok) due = await r.json(); } catch (e) { /* fallback */ }
  try { const r = await gh("/commits/main"); if (r.ok) lastCommit = Date.parse((await r.json()).commit.committer.date); } catch (e) { /* fine */ }
  const why = decide(MODE, new Date(), due, lastCommit);
  if (!why) return res(200, { state: "nothing_due" });
  const r = await gh(`/actions/workflows/${WF}/runs?per_page=1`);
  if (!r.ok) return res(502, { state: "error", detail: "github " + r.status });
  const last = ((await r.json()).workflow_runs || [])[0];
  if (last && (last.status !== "completed" || Date.now() - Date.parse(last.created_at) < COOLDOWN))
    return res(200, { state: "skipped", started: last.created_at, why });
  const inputs = MODE === "early" ? { dry_run: "false", early: "true" } : { dry_run: "false" };
  const d = await gh(`/actions/workflows/${WF}/dispatches`, { method: "POST", body: JSON.stringify({ ref: "main", inputs }) });
  if (d.status !== 204) return res(502, { state: "error", detail: "dispatch " + d.status });
  return res(202, { state: "started", started: new Date().toISOString(), why });
};
exports.decide = decide;
