// Data Aware grade request relay.
//
// The app sends {"app": "<package name or app name>"} and nothing else. This Worker:
// - reads only that one field of the request body. It never reads the IP address, headers,
//   cookies or user agent, and it writes no logs (observability is off in wrangler.toml);
// - stores only a count per app, never when or from where a request came;
// - once a day, files the day's requests as public GitHub issues in data-aware-catalog,
//   so an issue's time says nothing about when any one person asked.

const PACKAGE = /^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+$/;
const NAME = /^[\p{L}\p{N}][\p{L}\p{N} .&'+:!-]{0,59}$/u;
const MAX_BODY = 512;
const MAX_PER_RUN = 40; // stays well under the free plan's 50 outbound calls per run
const REPO = "toprahmin/data-aware-catalog";

/** Returns the cleaned app identifier, or null if the request isn't a valid one. */
export function cleanApp(raw) {
  if (typeof raw !== "string") return null;
  const app = raw.normalize("NFC").trim().replace(/\s+/g, " ");
  if (app.length < 2 || app.length > 120) return null;
  if (PACKAGE.test(app)) return app;
  return NAME.test(app) ? app : null;
}

async function handleRequest(request, env) {
  const url = new URL(request.url);
  if (url.pathname !== "/request") return new Response("Not found", { status: 404 });
  if (request.method !== "POST") return new Response("Use POST", { status: 405 });

  const text = await request.text();
  if (text.length > MAX_BODY) return new Response("Too large", { status: 413 });
  let app = null;
  try {
    app = cleanApp(JSON.parse(text).app);
  } catch (_) {
    app = null;
  }
  if (!app) return new Response("Send {\"app\": \"com.example.app\"}", { status: 400 });

  const key = "req:" + app;
  try {
    const count = parseInt((await env.REQUESTS.get(key)) || "0", 10) || 0;
    await env.REQUESTS.put(key, String(count + 1));
  } catch (_) {
    // KV allows one write per key per second and a daily write limit on the free plan.
    return new Response("Busy, try again later", { status: 503 });
  }
  return new Response(null, { status: 202 });
}

async function github(env, path, body) {
  const res = await fetch("https://api.github.com" + path, {
    method: "POST",
    headers: {
      Authorization: "Bearer " + env.GITHUB_TOKEN,
      Accept: "application/vnd.github+json",
      "User-Agent": "data-aware-grade-requests",
      "Content-Type": "application/json",
    },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error("GitHub " + res.status);
  return res.json();
}

function times(n) {
  return n === 1 ? "1 person" : n + " people";
}

/** Files waiting requests: a new issue per app, or a comment on the app's existing issue. */
export async function fileRequests(env) {
  const list = await env.REQUESTS.list({ prefix: "req:", limit: MAX_PER_RUN });
  for (const { name: key } of list.keys) {
    const app = key.slice(4);
    const count = parseInt((await env.REQUESTS.get(key)) || "0", 10) || 0;
    if (count < 1) { await env.REQUESTS.delete(key); continue; }
    const filed = await env.REQUESTS.get("filed:" + app);
    try {
      if (filed) {
        await github(env, `/repos/${REPO}/issues/${filed}/comments`, {
          body: `${times(count)} asked for this app again.`,
        });
      } else {
        const isPackage = PACKAGE.test(app);
        const issue = await github(env, `/repos/${REPO}/issues`, {
          title: "Grade request: " + app,
          labels: ["grade-request"],
          body: [
            "Requested anonymously from the Data Aware app.",
            "",
            isPackage ? "Package: `" + app + "`" : "App name as typed: " + app,
            isPackage ? "Google Play: https://play.google.com/store/apps/details?id=" + app : "",
            "",
            `${times(count)} asked for it. Requests are sent in once a day, so this issue's time doesn't show when anyone asked.`,
          ].filter((l, i, a) => l !== "" || a[i - 1] !== "").join("\n"),
        });
        await env.REQUESTS.put("filed:" + app, String(issue.number));
      }
      await env.REQUESTS.delete(key);
    } catch (_) {
      // Leave the count in place and try again tomorrow.
    }
  }
}

export default {
  fetch: handleRequest,
  scheduled(_event, env, ctx) {
    ctx.waitUntil(fileRequests(env));
  },
};
