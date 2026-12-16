// Netlify Function: start the GitHub "stats" workflow from the dashboard's Update button.
// GET  -> status of the latest stats run.  POST -> start a run unless one ran in the last 4 minutes.
// Netlify also calls it on a schedule (function_schedules in publish_stats.deploy), since GitHub's cron drops runs.
// Needs Netlify env var GITHUB_DISPATCH_TOKEN: fine-grained token, repo kanal-studio only, Actions: read and write.
//
// Runner choice (2026-12-16, Actions minutes ran out): the hourly tick starts a GitHub run only when no
// stats run has succeeded for STALE minutes (so ~every 4 h; the Update button still works any time).
// If a self-hosted runner (label "kanal") is ever added and has run lately, ticks go to it hourly for free. The Update button uses the PC only if a PC run succeeded recently (PC is probably on).
// The run title ("stats (pc)" / "stats (github)", run-name in stats.yml) says where a run went.
const REPO = "mordoss88/kanal-studio", WF = "stats.yml", COOLDOWN = 4 * 60e3;
const STALE = 240 * 60e3, PC_RECENT = 120 * 60e3;
const H = { "content-type": "application/json", "cache-control": "no-store" };
const res = (code, body) => ({ statusCode: code, headers: H, body: JSON.stringify(body) });
const isPc = (run) => /\(pc\)/.test(run.display_title || "");

exports.handler = async (event) => {
  const tok = process.env.GITHUB_DISPATCH_TOKEN;
  if (!tok) return res(503, { state: "not_set_up" });
  const gh = (p, o = {}) => fetch("https://api.github.com/repos/" + REPO + p, {
    ...o, headers: { authorization: "Bearer " + tok, accept: "application/vnd.github+json",
      "x-github-api-version": "2022-11-28", "user-agent": "kanal-studio-refresh" } });
  const r = await gh(`/actions/workflows/${WF}/runs?per_page=30`);
  if (!r.ok) return res(502, { state: "error", detail: "github " + r.status });
  const runs = (await r.json()).workflow_runs || [];
  const now = Date.now(), age = (run) => now - Date.parse(run.updated_at || run.created_at);
  const scheduled = /next_run/.test(event.body || "");   // Netlify's scheduler posts {"next_run": ...}
  // A PC run that is only queued (PC off) is not "running" for the button.
  const live = runs.filter((x) => !(isPc(x) && x.status === "queued"));
  const ok = runs.filter((x) => x.conclusion === "success");
  const lastOk = ok[0], pcOk = ok.find(isPc);

  if (scheduled) {
    const hostedBusy = runs.some((x) => !isPc(x) && x.status !== "completed");
    const stale = !lastOk || age(lastOk) > STALE;
    if (stale) return hostedBusy ? res(200, { state: "running" }) : dispatch(gh, "github");
    // No server/PC runner in use (2026-12-16, Milos chose trimming): only tick the PC if one ran lately.
    if (pcOk && age(pcOk) < PC_RECENT) return dispatch(gh, "pc");
    return res(200, { state: "fresh" });
  }
  const last = live[0];
  if (last) {
    if (last.status !== "completed") return res(200, { state: "running", started: last.created_at });
    const a = now - Date.parse(last.created_at);
    if (a < COOLDOWN) return res(200, { state: "recent", started: last.created_at, wait: Math.ceil((COOLDOWN - a) / 1000) });
  }
  if (event.httpMethod !== "POST") return res(200, { state: "idle" });
  return dispatch(gh, pcOk && age(pcOk) < PC_RECENT ? "pc" : "github");
};

async function dispatch(gh, runner) {
  const d = await gh(`/actions/workflows/${WF}/dispatches`, { method: "POST",
    body: JSON.stringify({ ref: "main", inputs: { runner } }) });
  if (d.status !== 204) return res(502, { state: "error", detail: "dispatch " + d.status });
  return res(202, { state: "started", runner, started: new Date().toISOString() });
}
