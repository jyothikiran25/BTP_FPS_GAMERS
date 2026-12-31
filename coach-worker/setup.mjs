// One-click setup for the economy coach. Run it with setup.bat (Windows) or `node setup.mjs`.
// 1 sign in to Cloudflare  2 deploy the Worker  3 store the HenrikDev key as a secret
// 4 test it  5 put its address on the website. Safe to run again at any time.
import { spawnSync } from "node:child_process";
import { existsSync, readFileSync, writeFileSync, rmSync } from "node:fs";
import { createInterface } from "node:readline/promises";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const REPO = "jyothikiran25/BTP_FPS_GAMERS";
const SITE = "https://jyothikiran25.github.io";
const DRY = process.env.COACH_SETUP_MOCK === "1"; // used only by the automated test
const WR = "npx --yes wrangler@4";

const step = (n, t) => console.log(`\n[${n}/5] ${t}`);
const stop = (t) => { console.log(`\nSTOPPED: ${t}\nNothing else was changed. Fix this and run setup again.`); process.exit(1); };
const sh = (cmd, opt = {}) => spawnSync(cmd, { cwd: here, shell: true, stdio: "inherit", ...opt });
async function ask(q) { const rl = createInterface({ input: process.stdin, output: process.stdout }); const a = await rl.question(q); rl.close(); return a.trim(); }

console.log("Economy coach setup");

step(1, "Cloudflare sign-in");
let who = sh(`${WR} whoami`, { stdio: ["ignore", "pipe", "pipe"], encoding: "utf8" });
if (!/logged in/i.test(who.stdout || "") || /not (logged in|authenticated)/i.test((who.stdout || "") + (who.stderr || ""))) {
  console.log("Your browser will open. Sign in, or create a free account there, then press Allow.");
  if (sh(`${WR} login`).status !== 0) stop("Cloudflare sign-in did not finish.");
} else console.log("Already signed in.");

step(2, "Deploying the coach server");
console.log("If it asks to register a workers.dev subdomain, answer y and type any short name.");
const outFile = join(tmpdir(), `coach-deploy-${Date.now()}.json`);
const dep = sh(`${WR} deploy`, { env: { ...process.env, WRANGLER_OUTPUT_FILE_PATH: outFile } });
if (dep.status !== 0) stop("The deploy failed. The message above says why.");
const lines = existsSync(outFile) ? readFileSync(outFile, "utf8").split("\n").filter(Boolean).map((l) => JSON.parse(l)) : [];
rmSync(outFile, { force: true });
let url = (lines.find((l) => l.type === "deploy")?.targets || []).map(String).find((t) => t.includes(".workers.dev"));
if (!url) url = await ask("Paste the workers.dev address printed above: ");
url = (/^https?:\/\//.test(url) ? url : "https://" + url).replace(/\/+$/, "");
if (!/^https:\/\/[a-z0-9.-]+\.workers\.dev$/i.test(url)) stop(`"${url}" is not a workers.dev address.`);
console.log("Server address:", url);

step(3, "HenrikDev key for Riot ID lookup");
const keyFile = [join(here, "henrik_key.txt"), resolve(here, "..", "henrik_key.txt")].find(existsSync);
if (keyFile) {
  const a = await ask(`Store the key from ${keyFile} as an encrypted secret in your Cloudflare account? (y/n) `);
  if (/^y/i.test(a)) {
    const r = sh(`${WR} secret put HENRIK_KEY`, { input: readFileSync(keyFile, "utf8").trim(), stdio: ["pipe", "inherit", "inherit"] });
    if (r.status !== 0) stop("The key could not be stored.");
  } else console.log("Skipped. Riot ID lookup stays off; the AI tips still work.");
} else {
  console.log("No henrik_key.txt found. Paste the key when asked (it stays hidden), or press Ctrl+C to stop.");
  if (sh(`${WR} secret put HENRIK_KEY`).status !== 0) console.log("No key stored. Riot ID lookup stays off; the AI tips still work.");
}

step(4, "Testing the server");
const headers = { Origin: SITE, "Content-Type": "application/json" };
let up = false;
for (let i = 0; i < 12 && !up; i++) { // a new workers.dev address can take a minute or two to start answering
  try { up = (await fetch(url + "/health")).ok; } catch { /* not ready yet */ }
  if (!up) { process.stdout.write("."); await new Promise((r) => setTimeout(r, DRY ? 50 : 10000)); }
}
if (!up) stop("The server is deployed but not answering yet. Wait a few minutes.");
const results = {};
try {
  const r = await fetch(url + "/coach", { method: "POST", headers, body: JSON.stringify({ diagnosis: { note: "setup test" }, messages: [{ role: "user", content: "Reply with one short sentence." }] }) });
  const j = await r.json();
  results.ai_tips = r.ok ? `working (${j.model})` : `NOT working: ${j.error}`;
} catch (e) { results.ai_tips = `NOT working: ${e.message}`; }
try { // a made-up ID: "no such player" proves the key was accepted
  const r = await fetch(url + "/valorant?name=setupcheckzz&tag=zz00&region=ap", { headers });
  const j = await r.json();
  results.riot_lookup = r.ok || r.status === 404 ? "key accepted" : `NOT working: ${j.error}`;
} catch (e) { results.riot_lookup = `NOT working: ${e.message}`; }
console.log("  AI tips:       ", results.ai_tips);
console.log("  Riot ID lookup:", results.riot_lookup);

step(5, "Connecting the website");
// Changes one small file on each branch, with your own GitHub sign-in, so the big repo is never downloaded.
const content = Buffer.from(JSON.stringify({ worker_url: url }, null, 2) + "\n").toString("base64");
let connected = true;
for (const [branch, path] of [["main", "docs/coach-config.json"], ["gh-pages", "coach-config.json"]]) {
  const cur = spawnSync("gh", ["api", `repos/${REPO}/contents/${path}?ref=${branch}`], { encoding: "utf8" });
  const old = cur.status === 0 ? JSON.parse(cur.stdout) : null;
  if (old && old.content.replace(/\s/g, "") === content) { console.log(`  ${branch}: already connected`); continue; }
  const body = JSON.stringify({ message: "Connect the economy coach server", content, branch, ...(old ? { sha: old.sha } : {}) });
  const put = spawnSync("gh", ["api", "-X", "PUT", `repos/${REPO}/contents/${path}`, "--input", "-"], { input: body, encoding: "utf8" });
  if (put.status !== 0) { connected = false; console.log(`  ${branch}: failed. ${(put.stderr || String(put.error || "")).trim()}`); } else console.log(`  ${branch}: updated`);
}
writeFileSync(join(here, "setup-result.json"), JSON.stringify({ worker_url: url, ...results, website_connected: connected, finished: new Date().toISOString() }, null, 2));
if (!connected) stop("GitHub could not be updated. Run `gh auth login` first.");
console.log(`\nDONE. In about 2 minutes, open ${SITE}/BTP_FPS_GAMERS/coach.html`);
