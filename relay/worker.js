// phase_correction report relay: a Cloudflare Worker that receives the ZIP a
// user builds and sends from the web panel (Past tests -> Report), keeps it
// in Workers KV for 90 days and opens an issue in the developer's PRIVATE
// repository. A report the user marked "public" is published as an issue in
// the public repository only after the developer adds the `publish` label
// (see publish.yml). Nobody needs an account to send a report.
//
// What it never keeps: IP addresses (used only by the rate limiter, not
// stored), cookies, anything outside the ZIP and the short form fields.
//
// Bindings (wrangler.toml): REPORTS (KV), LIMITER (rate limit, optional).
// Secrets: GITHUB_TOKEN (fine-grained, Issues read/write on both
// repositories), HMAC_SECRET (random, 32+ bytes), ADMIN_TOKEN (random).
// Vars: PRIVATE_REPO ("owner/name"), PUBLIC_REPO ("owner/name").

const VERSION = 1;
const MAX_ZIP = 20e6;            // bytes; the panel stops at the same size
const MAX_FILES = 64;
const MAX_TEXT = 4000;           // comment
const MAX_CONTACT = 120;
const MAX_SUMMARY = 20;          // lines
const TTL = 90 * 86400;          // seconds a report is kept
const POW_BITS = 18;             // about 260k hashes: 1-3 s in the panel
const CHALLENGE_AGE = 600;       // seconds
const DAILY_CAP = 200;           // reports per day for the whole service
const NAME_RX = /^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$/;
const CODE_RX = /^PC-[A-Z2-9]{4}-[A-Z2-9]{4}$/;

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type",
  "Access-Control-Max-Age": "86400",
};

function json(obj, status = 200) {
  return new Response(JSON.stringify(obj), {
    status, headers: { "Content-Type": "application/json", ...CORS } });
}
const fail = (status, error) => json({ error }, status);
const enc = new TextEncoder();

function hex(buf) {
  return [...new Uint8Array(buf)].map(b => b.toString(16).padStart(2, "0")).join("");
}
async function sha256(text) {
  return hex(await crypto.subtle.digest("SHA-256", enc.encode(text)));
}
async function hmac(secret, text) {
  const key = await crypto.subtle.importKey("raw", enc.encode(secret),
    { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return hex(await crypto.subtle.sign("HMAC", key, enc.encode(text)));
}
function same(a, b) {
  if (typeof a !== "string" || typeof b !== "string" || a.length !== b.length) return false;
  let d = 0;
  for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return d === 0;
}
function randomCode() {
  const abc = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789", b = crypto.getRandomValues(new Uint8Array(8));
  const s = [...b].map(x => abc[x % abc.length]).join("");
  return `PC-${s.slice(0, 4)}-${s.slice(4)}`;
}
function randomToken() { return hex(crypto.getRandomValues(new Uint8Array(24))); }

// --------------------------------------------------------------- proof of work
async function challenge(env, now) {
  const t = Math.floor(now / 1000), r = randomToken().slice(0, 16);
  const c = `${t}.${r}`;
  return { challenge: `${c}.${(await hmac(env.HMAC_SECRET, "pow:" + c)).slice(0, 32)}`, bits: POW_BITS };
}
async function checkWork(env, now, ch, nonce) {
  const m = /^(\d{9,12})\.([0-9a-f]{16})\.([0-9a-f]{32})$/.exec(ch || "");
  if (!m || !/^\d{1,12}$/.test(nonce || "")) return "bad challenge";
  if (!same((await hmac(env.HMAC_SECRET, `pow:${m[1]}.${m[2]}`)).slice(0, 32), m[3])) return "bad challenge";
  const age = now / 1000 - Number(m[1]);
  if (age < -60 || age > CHALLENGE_AGE) return "challenge expired, try again";
  const h = await sha256(`${ch}:${nonce}`);
  if (parseInt(h.slice(0, 8), 16) >= 2 ** (32 - POW_BITS)) return "bad proof of work";
  if (await env.REPORTS.get("pow:" + m[2])) return "challenge already used";
  await env.REPORTS.put("pow:" + m[2], "1", { expirationTtl: CHALLENGE_AGE + 120 });
  return null;
}

// --------------------------------------------------------------- ZIP check
// The panel writes stored (uncompressed) entries with plain names. Anything
// else is refused: no folders, no compression, no duplicates.
function readZip(buf) {
  const u = new Uint8Array(buf), dv = new DataView(buf);
  if (u.length < 22) throw new Error("not a ZIP");
  let e = -1;
  for (let i = u.length - 22; i >= Math.max(0, u.length - 22 - 65535); i--)
    if (dv.getUint32(i, true) === 0x06054b50) { e = i; break; }
  if (e < 0) throw new Error("not a ZIP");
  const count = dv.getUint16(e + 10, true), cenSize = dv.getUint32(e + 12, true), cenOff = dv.getUint32(e + 16, true);
  if (count > MAX_FILES) throw new Error("too many files");
  if (cenOff + cenSize > e) throw new Error("broken ZIP");
  const files = new Map(), dec = new TextDecoder("utf-8", { fatal: true });
  let p = cenOff;
  for (let k = 0; k < count; k++) {
    if (p + 46 > e || dv.getUint32(p, true) !== 0x02014b50) throw new Error("broken ZIP");
    const method = dv.getUint16(p + 10, true), csize = dv.getUint32(p + 20, true), size = dv.getUint32(p + 24, true);
    const nlen = dv.getUint16(p + 28, true), xlen = dv.getUint16(p + 30, true), clen = dv.getUint16(p + 32, true);
    const off = dv.getUint32(p + 42, true);
    const name = dec.decode(u.subarray(p + 46, p + 46 + nlen));
    if (method !== 0 || csize !== size) throw new Error("compressed entries are not accepted");
    if (!NAME_RX.test(name) || files.has(name)) throw new Error("bad file name in the ZIP: " + name.slice(0, 40));
    if (off + 30 > cenOff || dv.getUint32(off, true) !== 0x04034b50) throw new Error("broken ZIP");
    const start = off + 30 + dv.getUint16(off + 26, true) + dv.getUint16(off + 28, true);
    if (start + size > cenOff) throw new Error("broken ZIP");
    files.set(name, u.subarray(start, start + size));
    p += 46 + nlen + xlen + clen;
  }
  if (!files.has("manifest.json")) throw new Error("no manifest.json");
  let manifest;
  try { manifest = JSON.parse(dec.decode(files.get("manifest.json"))); } catch (err) { throw new Error("manifest.json is not JSON"); }
  if (!manifest || manifest.type !== "phase_correction-report") throw new Error("not a phase_correction report");
  return { files, manifest };
}

// --------------------------------------------------------------- form fields
function str(x, max) { return typeof x === "string" ? x.replace(/\r/g, "").slice(0, max) : ""; }
function readMeta(text) {
  let m;
  try { m = JSON.parse(text || ""); } catch (err) { return null; }
  if (!m || typeof m !== "object") return null;
  const dest = m.dest === "public" ? "public" : m.dest === "private" ? "private" : null;
  if (!dest) return null;
  const kind = ["result", "problem", "question"].includes(m.kind) ? m.kind : "result";
  const line = (x, max) => str(x, max).replace(/\n/g, " ").trim();
  return { dest, kind, plugin: str(m.plugin, 40), comment: str(m.comment, MAX_TEXT),
    printer: line(m.printer, 80), title: line(m.title, 120), detected: line(m.detected, 400),
    contact: str(m.contact, MAX_CONTACT).replace(/\n/g, " "),
    summary: (Array.isArray(m.summary) ? m.summary : []).slice(0, MAX_SUMMARY).map(s => str(s, 300).replace(/\n/g, " ")) };
}

// --------------------------------------------------------------- GitHub
// user text goes into a code block (no markdown, no @mentions, no links)
function block(text) {
  const runs = (text.match(/`+/g) || []).map(s => s.length);
  const fence = "`".repeat(Math.max(3, ...runs.map(n => n + 1)));
  return `${fence}text\n${text}\n${fence}`;
}
async function github(env, method, path, body) {
  const res = await fetch("https://api.github.com" + path, {
    method,
    headers: { Authorization: `Bearer ${env.GITHUB_TOKEN}`, Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "phase-correction-relay",
      "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  const j = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(`GitHub ${res.status}: ${j.message || ""}`.trim());
  return j;
}
const KIND_NAME = { result: "Test result", problem: "Problem or bug", question: "Question or idea" };
const KIND_TAG = { result: "test", problem: "problem", question: "question" };
// issue title: user text, one line; GitHub does not render markdown in titles
function issueTitle(meta, fallback) {
  const what = meta.title || meta.summary[0] || fallback;
  return `${meta.printer ? meta.printer + ": " : ""}${what}`.slice(0, 150);
}
function issueText(code, meta, zip, link, forPublic) {
  const files = [...zip.files.entries()].map(([n, d]) => `| \`${n}\` | ${d.length} |`).join("\n");
  const lines = [
    `Report **${code}** sent from the web panel (phase_correction ${meta.plugin || "?"}).`,
    forPublic ? "" : `Wanted: **${meta.dest === "public" ? "public (add the `publish` label to publish it)" : "private, developer only"}**`,
    "",
    `**${KIND_NAME[meta.kind]}**`,
    "",
    "### Printer",
    block(meta.printer || "(not given)"),
    meta.detected ? "Found on the printer:\n" + block(meta.detected) : "",
    "",
    "### Tests",
    meta.summary.length ? block(meta.summary.join("\n")) : "_none picked_",
    "",
    "### Comment",
    meta.comment.trim() ? block(meta.comment.trim()) : "_none_",
  ];
  if (!forPublic) lines.push("", "### Contact", meta.contact.trim() ? block(meta.contact.trim()) : "_none_");
  lines.push("", `### Files ([download the ZIP](${link}))`, "| file | bytes |", "|---|---|", files);
  if (!forPublic) lines.push("", `<!-- pc-report:${code} -->`, `_Kept until ${new Date(Date.now() + TTL * 1000).toISOString().slice(0, 10)} unless the reporter deletes it._`);
  return lines.join("\n");
}

// --------------------------------------------------------------- handlers
async function postReport(req, env, ctx, now) {
  const len = Number(req.headers.get("Content-Length") || 0);
  if (len > MAX_ZIP + 64e3) return fail(413, "report too big");
  if (env.LIMITER) {
    const ip = req.headers.get("CF-Connecting-IP") || "?";
    const { success } = await env.LIMITER.limit({ key: ip });
    if (!success) return fail(429, "too many reports, try again in a minute");
  }
  const day = "day:" + new Date(now).toISOString().slice(0, 10);
  const used = Number(await env.REPORTS.get(day) || 0);
  if (used >= DAILY_CAP) return fail(503, "the service has had too many reports today, try tomorrow or save the ZIP");
  let form;
  try { form = await req.formData(); } catch (err) { return fail(400, "bad form"); }
  const why = await checkWork(env, now, form.get("challenge"), form.get("nonce"));
  if (why) return fail(400, why);
  const meta = readMeta(form.get("meta"));
  if (!meta) return fail(400, "bad meta");
  const file = form.get("bundle");
  if (!file || typeof file === "string") return fail(400, "no bundle");
  if (file.size > MAX_ZIP) return fail(413, "report too big");
  const buf = await file.arrayBuffer();
  let zip;
  try { zip = readZip(buf); } catch (err) { return fail(400, err.message); }
  let code;
  for (let i = 0; i < 5 && (!code || await env.REPORTS.get("zip:" + code)); i++) code = randomCode();
  const token = randomToken();
  const info = { v: VERSION, dest: meta.dest, created: new Date(now).toISOString(), del: await sha256(token),
    issue: null, public_issue: null, public: false, bytes: buf.byteLength };
  const origin = new URL(req.url).origin;
  const link = `${origin}/v1/file/${code}?k=${(await hmac(env.HMAC_SECRET, "dl:" + code)).slice(0, 32)}`;
  try {
    const issue = await github(env, "POST", `/repos/${env.PRIVATE_REPO}/issues`, {
      title: `${code} [${KIND_TAG[meta.kind]}]${meta.dest === "public" ? " [wants public]" : ""} ${issueTitle(meta, "report")}`,
      body: issueText(code, meta, zip, link, false),
      labels: [meta.dest === "public" ? "wants-public" : "private"],
    });
    info.issue = issue.number;
  } catch (err) {
    // the report is still stored; the developer finds it in KV
    console.log("issue not created for", code, err.message);
  }
  // Workers KV free plan: 1000 writes a day, so as few writes as possible
  await env.REPORTS.put("zip:" + code, buf, { expirationTtl: TTL, metadata: info });
  if (meta.dest === "public") await env.REPORTS.put("meta:" + code, JSON.stringify(meta), { expirationTtl: TTL });
  await env.REPORTS.put(day, String(used + 1), { expirationTtl: 2 * 86400 });
  return json({ code, delete_token: token, dest: meta.dest });
}

async function getFile(code, url, env) {
  if (!CODE_RX.test(code)) return fail(404, "no such report");
  const { value, metadata } = await env.REPORTS.getWithMetadata("zip:" + code, { type: "arrayBuffer" });
  if (!value) return fail(404, "no such report");
  const k = url.searchParams.get("k") || "";
  const ok = (metadata && metadata.public) || same(k, (await hmac(env.HMAC_SECRET, "dl:" + code)).slice(0, 32));
  if (!ok) return fail(403, "this report is private");
  return new Response(value, { headers: { "Content-Type": "application/zip",
    "Content-Disposition": `attachment; filename="${code}.zip"`, "X-Content-Type-Options": "nosniff", ...CORS } });
}

async function deleteReport(code, req, env) {
  if (!CODE_RX.test(code)) return fail(404, "no such report");
  let body;
  try { body = await req.json(); } catch (err) { return fail(400, "bad request"); }
  const { value, metadata } = await env.REPORTS.getWithMetadata("zip:" + code, { type: "arrayBuffer" });
  if (!value) return fail(404, "no such report");
  if (!metadata || !same(await sha256(String(body && body.token || "")), metadata.del)) return fail(403, "wrong token");
  await env.REPORTS.delete("zip:" + code);
  await env.REPORTS.delete("meta:" + code);
  const note = { body: "The reporter deleted this report; the ZIP is gone." };
  try {
    if (metadata.issue) {
      await github(env, "POST", `/repos/${env.PRIVATE_REPO}/issues/${metadata.issue}/comments`, note);
      await github(env, "PATCH", `/repos/${env.PRIVATE_REPO}/issues/${metadata.issue}`, { state: "closed" });
    }
    if (metadata.public_issue)
      await github(env, "PATCH", `/repos/${env.PUBLIC_REPO}/issues/${metadata.public_issue}`,
        { body: "The reporter deleted this report.", state: "closed" });
  } catch (err) { console.log("delete note failed", code, err.message); }
  return json({ deleted: code });
}

// called by publish.yml (label `publish` in the private repository) or by hand
async function publish(code, req, env) {
  const auth = req.headers.get("Authorization") || "";
  if (!env.ADMIN_TOKEN || !same(auth, "Bearer " + env.ADMIN_TOKEN)) return fail(403, "forbidden");
  if (!CODE_RX.test(code)) return fail(404, "no such report");
  const { value, metadata } = await env.REPORTS.getWithMetadata("zip:" + code, { type: "arrayBuffer" });
  if (!value) return fail(404, "no such report");
  if (metadata.dest !== "public") return fail(409, "the reporter did not agree to publish this report");
  if (metadata.public_issue) return json({ code, issue: metadata.public_issue });
  const meta = JSON.parse(await env.REPORTS.get("meta:" + code) || "null");
  if (!meta) return fail(409, "report details are missing");
  const zip = readZip(value);
  const link = `${new URL(req.url).origin}/v1/file/${code}`;
  const issue = await github(env, "POST", `/repos/${env.PUBLIC_REPO}/issues`, {
    title: `[${KIND_TAG[meta.kind] || "test"}] ${issueTitle(meta, code)}`,
    body: issueText(code, meta, zip, link, true) + "\n\n_Sent from the web panel without a GitHub account; the reporter can delete it._",
  });
  const info = { ...metadata, public: true, public_issue: issue.number };
  // a published report stays until the reporter or the developer deletes it
  await env.REPORTS.put("zip:" + code, value, { metadata: info });
  await env.REPORTS.put("meta:" + code, JSON.stringify(meta));
  return json({ code, issue: issue.number, url: issue.html_url });
}

export default {
  async fetch(req, env, ctx) {
    const url = new URL(req.url), now = Date.now();
    if (req.method === "OPTIONS") return new Response(null, { status: 204, headers: CORS });
    try {
      if (req.method === "GET" && url.pathname === "/v1/challenge") return json(await challenge(env, now));
      if (req.method === "POST" && url.pathname === "/v1/report") return await postReport(req, env, ctx, now);
      let m = /^\/v1\/file\/([^/]+)$/.exec(url.pathname);
      if (req.method === "GET" && m) return await getFile(m[1], url, env);
      m = /^\/v1\/report\/([^/]+)\/delete$/.exec(url.pathname);
      if (req.method === "POST" && m) return await deleteReport(m[1], req, env);
      m = /^\/v1\/publish\/([^/]+)$/.exec(url.pathname);
      if (req.method === "POST" && m) return await publish(m[1], req, env);
      if (req.method === "GET" && url.pathname === "/")
        return new Response("phase_correction report relay. Source: https://github.com/tetsu97/klipper-phase-correction/tree/main/relay\n",
          { headers: { "Content-Type": "text/plain", ...CORS } });
      return fail(404, "not found");
    } catch (err) {
      console.log("error", err && err.stack || err);
      return fail(500, "server error");
    }
  },
};
