// Netlify Function: start the GitHub "post" workflow in TikTok-early mode (inbox uploads ~75 min before the slot).
// Scheduled as "early-tick" (13:15/13:45 and 17:15/17:45 UTC = 14:15 Kiki Tells and 18:45 Istorija, Belgrade winter).
// Skips if a post run is already going or started in the last 3 minutes. Needs GITHUB_DISPATCH_TOKEN (Actions read/write).
const REPO = "mordoss88/kanal-studio", WF = "post.yml", COOLDOWN = 3 * 60e3;
const H = { "content-type": "application/json", "cache-control": "no-store" };
const res = (code, body) => ({ statusCode: code, headers: H, body: JSON.stringify(body) });

exports.handler = async () => {
  const tok = process.env.GITHUB_DISPATCH_TOKEN;
  if (!tok) return res(503, { state: "not_set_up" });
  const gh = (p, o = {}) => fetch("https://api.github.com/repos/" + REPO + p, {
    ...o, headers: { authorization: "Bearer " + tok, accept: "application/vnd.github+json",
      "x-github-api-version": "2022-11-28", "user-agent": "kanal-studio-post-early-tick" } });
  const r = await gh(`/actions/workflows/${WF}/runs?per_page=1`);
  if (!r.ok) return res(502, { state: "error", detail: "github " + r.status });
  const last = ((await r.json()).workflow_runs || [])[0];
  if (last && (last.status !== "completed" || Date.now() - Date.parse(last.created_at) < COOLDOWN))
    return res(200, { state: "skipped", started: last.created_at });
  const d = await gh(`/actions/workflows/${WF}/dispatches`, { method: "POST",
    body: JSON.stringify({ ref: "main", inputs: { dry_run: "false", early: "true" } }) });
  if (d.status !== 204) return res(502, { state: "error", detail: "dispatch " + d.status });
  return res(202, { state: "started", started: new Date().toISOString() });
};
