// Netlify Function "video": the dashboard's Download button on a planned video (2026-12-16).
// GET ?id=<video id> -> 302 to a short-lived GitHub download link for that video's mp4 (Release asset).
// Only videos listed in this site's stats.json "planned", "library" or "tiktok" with a "dl" asset can be fetched.
// The page's player (Watch, 2026-12-31) uses the same link: <video> follows the redirect and can seek.
// &for=tiktok (Waiting on TikTok, 2026-12-29) takes the "tiktok" row, whose file is the TikTok cut if there is one.
// The repo is private, so it needs GITHUB_DISPATCH_TOKEN with "Contents: Read-only" (besides Actions).
// Netlify functions can't send a whole video (6 MB limit), so GitHub serves the file itself.
const REPO = "mordoss88/kanal-studio";
const SITE = (process.env.URL || "https://autopilot-istorija.netlify.app") + "/" + (process.env.STATS_PATH || "stats-x7k2");
const page = (code, text) => ({ statusCode: code, headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store" },
  body: `<!doctype html><meta name=viewport content="width=device-width"><body style="font:16px system-ui;padding:24px;max-width:560px">${text}<p><a href="${SITE}/">Back to the dashboard</a></body>` });

exports.handler = async (event) => {
  const id = ((event.queryStringParameters || {}).id || "").trim();
  if (!/^[a-z0-9][a-z0-9-]{0,80}$/.test(id)) return page(400, "Unknown video.");
  const tok = process.env.GITHUB_DISPATCH_TOKEN;
  if (!tok) return page(503, "Download isn't switched on yet (Netlify env var GITHUB_DISPATCH_TOKEN is missing).");
  let item;
  try {
    const r = await fetch(SITE + "/stats.json", { headers: { "cache-control": "no-cache" } });
    const d = await r.json(), tt = (event.queryStringParameters || {}).for === "tiktok";
    const find = (list) => (list || []).find((x) => x.id === id && x.dl);
    item = tt ? find(d.tiktok) : find(d.planned) || find(d.library);
  } catch (e) { return page(502, "Couldn't read the dashboard data. Try again in a minute."); }
  if (!item || !item.dl || !/^\d+$/.test(String(item.dl.asset))) return page(404, "This video has no file to download yet (not handed over, or no longer on the list).");
  const r = await fetch(`https://api.github.com/repos/${REPO}/releases/assets/${item.dl.asset}`, {
    redirect: "manual", headers: { authorization: "Bearer " + tok, accept: "application/octet-stream",
      "x-github-api-version": "2022-11-28", "user-agent": "kanal-studio-video" } });
  const to = r.headers.get("location");
  if (r.status >= 300 && r.status < 400 && to) return { statusCode: 302, headers: { location: to, "cache-control": "no-store" }, body: "" };
  if (r.status === 403 || r.status === 404)
    return page(502, "GitHub refused the download. The token GITHUB_DISPATCH_TOKEN in Netlify needs the permission <b>Contents: Read-only</b> on kanal-studio (GitHub &rarr; Settings &rarr; Developer settings &rarr; Fine-grained tokens &rarr; edit the token).");
  return page(502, "GitHub answered " + r.status + ". Try again in a minute.");
};
