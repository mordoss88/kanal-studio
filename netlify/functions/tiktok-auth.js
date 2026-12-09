// Netlify Function: finish a TikTok login without copy/paste.
// callback.html POSTs {code, state} here when TikTok redirects back with state "tiktok:<channel>";
// this starts the GitHub workflow tiktok-auth.yml, which swaps the code for tokens and saves them
// to the repo secret TIKTOK_TOKENS. Uses the same Netlify env var as refresh.js (GITHUB_DISPATCH_TOKEN).
// Safe against junk calls: only TikTok sandbox target users (Milos's accounts) can produce a code,
// codes are single-use, and the workflow refuses to swap a channel to a different TikTok account.
const REPO = "mordoss88/kanal-studio", WF = "tiktok-auth.yml";
const H = { "content-type": "application/json", "cache-control": "no-store" };
const res = (code, body) => ({ statusCode: code, headers: H, body: JSON.stringify(body) });

exports.handler = async (event) => {
  if (event.httpMethod !== "POST") return res(405, { state: "post_only" });
  const tok = process.env.GITHUB_DISPATCH_TOKEN;
  if (!tok) return res(503, { state: "not_set_up" });
  let b;
  try { b = JSON.parse(event.body || "{}"); } catch { return res(400, { state: "bad_body" }); }
  const m = /^tiktok:([a-z0-9_-]{1,40})$/.exec(b.state || "");
  const code = String(b.code || "");
  if (!m || !code || code === "forget" || code.length > 512) return res(400, { state: "bad_request" });  // forget: manual runs only
  const gh = (p, o = {}) => fetch(`https://api.github.com/repos/${REPO}/actions/workflows/${WF}` + p, {
    ...o, headers: { authorization: "Bearer " + tok, accept: "application/vnd.github+json",
      "x-github-api-version": "2022-11-28", "user-agent": "kanal-studio-tiktok-auth" } });
  // GitHub keeps only one pending run per concurrency group and cancels the older one, so while a
  // login is being saved, answer "busy" and let callback.html retry (two logins in a row lost one on Dec 8).
  for (const st of ["queued", "in_progress", "pending", "waiting"]) {
    const r = await gh(`/runs?status=${st}&per_page=1`);
    if (r.ok && ((await r.json()).total_count || 0) > 0) return res(409, { state: "busy" });
  }
  const d = await gh("/dispatches", { method: "POST", body: JSON.stringify({ ref: "main", inputs: { channel: m[1], code } }) });
  if (d.status !== 204) return res(502, { state: "error", detail: "dispatch " + d.status });
  return res(202, { state: "started", channel: m[1] });
};
