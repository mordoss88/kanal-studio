// Netlify Function "post-now": the dashboard's Post it button on a planned video (Milos 2026-12-16).
// POST {"id": "<video id>"} -> starts post.yml live with input post_now=<id> (autopilot.cli.post_now:
//   every platform the video still misses, right now instead of at its slot).
// GET ?id=<video id>       -> state of the latest "post now <id>" run, so the page can follow it.
// Only videos listed in this site's stats.json "planned" with can_post (queued for the Actions runner).
// A second tap within 15 min of the last run for the same video is refused (no double posts).
// Needs GITHUB_DISPATCH_TOKEN (Actions read/write), the same token as refresh.js.
const REPO = "mordoss88/kanal-studio", WF = "post.yml", AGAIN = 15 * 60e3;
const SITE = (process.env.URL || "https://autopilot-istorija.netlify.app") + "/" + (process.env.STATS_PATH || "stats-x7k2");
const H = { "content-type": "application/json", "cache-control": "no-store" };
const res = (code, body) => ({ statusCode: code, headers: H, body: JSON.stringify(body) });
const ok = (id) => /^[a-z0-9][a-z0-9-]{0,80}$/.test(id || "");

exports.handler = async (event) => {
  const tok = process.env.GITHUB_DISPATCH_TOKEN;
  if (!tok) return res(503, { state: "not_set_up" });
  const gh = (p, o = {}) => fetch("https://api.github.com/repos/" + REPO + p, {
    ...o, headers: { authorization: "Bearer " + tok, accept: "application/vnd.github+json",
      "x-github-api-version": "2022-11-28", "user-agent": "kanal-studio-post-now" } });
  let id = (event.queryStringParameters || {}).id;
  if (event.httpMethod === "POST") { try { id = JSON.parse(event.body || "{}").id; } catch (e) { id = ""; } }
  if (!ok(id)) return res(400, { state: "bad_id" });
  const r = await gh(`/actions/workflows/${WF}/runs?event=workflow_dispatch&per_page=30`);
  if (!r.ok) return res(502, { state: "error", detail: "github " + r.status });
  const run = ((await r.json()).workflow_runs || []).find((x) => x.display_title === "post now " + id);
  const info = run && { started: run.created_at, status: run.status, conclusion: run.conclusion, url: run.html_url };
  if (event.httpMethod !== "POST") return res(200, info ? { state: "found", ...info } : { state: "none" });
  if (info && (run.status !== "completed" || Date.now() - Date.parse(run.created_at) < AGAIN))
    return res(200, { state: run.status !== "completed" ? "running" : "recent", ...info });
  let item;
  try {
    const s = await fetch(SITE + "/stats.json", { headers: { "cache-control": "no-cache" } });
    item = ((await s.json()).planned || []).find((x) => x.id === id);
  } catch (e) { return res(502, { state: "error", detail: "stats.json" }); }
  if (!item || !item.can_post) return res(409, { state: "not_allowed" });
  const d = await gh(`/actions/workflows/${WF}/dispatches`, { method: "POST",
    body: JSON.stringify({ ref: "main", inputs: { dry_run: "false", post_now: id } }) });
  if (d.status !== 204) return res(502, { state: "error", detail: "dispatch " + d.status });
  return res(202, { state: "started", started: new Date().toISOString() });
};
