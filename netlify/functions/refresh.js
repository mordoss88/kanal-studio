// Netlify Function: start the GitHub "stats" workflow from the dashboard's Update button.
// GET  -> status of the latest stats run.  POST -> start a run unless one ran in the last 4 minutes.
// Netlify also calls it on a schedule (function_schedules in publish_stats.deploy), since GitHub's cron drops runs.
// Needs Netlify env var GITHUB_DISPATCH_TOKEN: fine-grained token, repo kanal-studio only, Actions: read and write.
const REPO = "mordoss88/kanal-studio", WF = "stats.yml", COOLDOWN = 4 * 60e3;
const H = { "content-type": "application/json", "cache-control": "no-store" };
const res = (code, body) => ({ statusCode: code, headers: H, body: JSON.stringify(body) });

exports.handler = async (event) => {
  const tok = process.env.GITHUB_DISPATCH_TOKEN;
  if (!tok) return res(503, { state: "not_set_up" });
  const gh = (p, o = {}) => fetch("https://api.github.com/repos/" + REPO + p, {
    ...o, headers: { authorization: "Bearer " + tok, accept: "application/vnd.github+json",
      "x-github-api-version": "2022-11-28", "user-agent": "kanal-studio-refresh" } });
  const r = await gh(`/actions/workflows/${WF}/runs?per_page=1`);
  if (!r.ok) return res(502, { state: "error", detail: "github " + r.status });
  const last = ((await r.json()).workflow_runs || [])[0];
  if (last) {
    const age = Date.now() - Date.parse(last.created_at);
    if (last.status !== "completed") return res(200, { state: "running", started: last.created_at });
    if (age < COOLDOWN) return res(200, { state: "recent", started: last.created_at, wait: Math.ceil((COOLDOWN - age) / 1000) });
  }
  if (event.httpMethod !== "POST") return res(200, { state: "idle" });
  const d = await gh(`/actions/workflows/${WF}/dispatches`, { method: "POST", body: JSON.stringify({ ref: "main" }) });
  if (d.status !== 204) return res(502, { state: "error", detail: "dispatch " + d.status });
  return res(202, { state: "started", started: new Date().toISOString() });
};
