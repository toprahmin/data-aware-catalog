// node relay/test.mjs : checks request handling and daily filing with fake KV and GitHub.
import assert from "node:assert/strict";
import worker, { cleanApp, fileRequests } from "./worker.js";

class FakeKV {
  constructor() { this.m = new Map(); }
  async get(k) { return this.m.has(k) ? this.m.get(k) : null; }
  async put(k, v) { this.m.set(k, String(v)); }
  async delete(k) { this.m.delete(k); }
  async list({ prefix, limit }) {
    return { keys: [...this.m.keys()].filter((k) => k.startsWith(prefix)).slice(0, limit).map((name) => ({ name })) };
  }
}

assert.equal(cleanApp("com.spotify.music"), "com.spotify.music");
assert.equal(cleanApp("  My  Cool App "), "My Cool App");
assert.equal(cleanApp("Café Néo"), "Café Néo");
for (const bad of [null, 3, "", "x", "<script>", "a".repeat(200), "@everyone ping", "http://x.com"]) assert.equal(cleanApp(bad), null, String(bad));

const env = { REQUESTS: new FakeKV(), GITHUB_TOKEN: "t" };
const post = (body, path = "/request", headers = {}) =>
  worker.fetch(new Request("https://relay.example" + path, { method: "POST", body, headers }), env);

assert.equal((await post(JSON.stringify({ app: "com.example.app" }), "/request", { "X-Forwarded-For": "1.2.3.4", Cookie: "id=9" })).status, 202);
assert.equal((await post(JSON.stringify({ app: "com.example.app", device: "pixel", email: "a@b.c" }))).status, 202);
assert.equal((await post(JSON.stringify({ app: "Neat App" }))).status, 202);
assert.equal((await post("not json")).status, 400);
assert.equal((await post(JSON.stringify({ app: "<b>" }))).status, 400);
assert.equal((await post(JSON.stringify({ app: "x".repeat(600) }))).status, 413);
assert.equal((await post("{}", "/other")).status, 404);
assert.equal((await worker.fetch(new Request("https://relay.example/request"), env)).status, 405);

// Only the app and a count are stored. Nothing from headers or extra fields.
assert.deepEqual([...env.REQUESTS.m.entries()].sort(), [["req:Neat App", "1"], ["req:com.example.app", "2"]]);

const calls = [];
globalThis.fetch = async (url, init) => {
  calls.push({ url, body: JSON.parse(init.body) });
  return new Response(JSON.stringify({ number: 41 + calls.length }), { status: 201 });
};
await fileRequests(env);
assert.equal(calls.length, 2);
const created = calls.find((c) => c.body.title === "Grade request: com.example.app");
assert.ok(created && created.url.endsWith("/repos/toprahmin/data-aware-catalog/issues"));
assert.deepEqual(created.body.labels, ["grade-request"]);
assert.match(created.body.body, /2 people asked/);
assert.ok(!/1\.2\.3\.4|pixel|a@b\.c|id=9/.test(JSON.stringify(calls)));
assert.ok(!env.REQUESTS.m.has("req:com.example.app"));
assert.ok(env.REQUESTS.m.has("filed:com.example.app"));

// A later request for the same app becomes a comment on its issue, not a new issue.
calls.length = 0;
await post(JSON.stringify({ app: "com.example.app" }));
await fileRequests(env);
assert.equal(calls.length, 1);
assert.match(calls[0].url, /\/issues\/\d+\/comments$/);
assert.equal(calls[0].body.body, "1 person asked for this app again.");

// A GitHub failure keeps the count for the next day.
globalThis.fetch = async () => new Response("no", { status: 500 });
await post(JSON.stringify({ app: "org.other.app" }));
await fileRequests(env);
assert.equal(env.REQUESTS.m.get("req:org.other.app"), "1");

console.log("relay tests passed");
