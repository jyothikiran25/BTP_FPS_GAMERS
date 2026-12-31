// Economy coach backend: a Cloudflare Worker that turns the website's
// rule-based diagnosis into written advice with an open-weight model.
// The model runs on Workers AI through the AI binding, so no API key exists
// anywhere: not in this file, not on the website.

const PRIMARY = "@cf/openai/gpt-oss-120b";
const FALLBACK = "@cf/meta/llama-3.3-70b-instruct-fp8-fast";

const ALLOWED_ORIGINS = [
  "https://jyothikiran25.github.io",
  "http://localhost:8000",
  "http://127.0.0.1:8000",
];

const MAX_TURNS = 12;          // follow-up messages kept per conversation
const MAX_CHARS = 1200;        // per user message
const MAX_DIAG_CHARS = 9000;   // diagnosis JSON sent by the page

const SYSTEM = `You are an economy coach for tactical FPS players (CS:GO, CS2, VALORANT).
You are part of a research tool. The page has already measured the player and sends you a DIAGNOSIS in JSON.

How the measurements work (explain them in plain words if asked):
- Round Impact Rating (RIR): how much a player's actions in a round changed the team's chance of winning it, in win-percentage points.
- Expected RIR: what a gradient-boosting model predicts the player should produce given their money, loadout, side and score.
- Economic Efficiency (EE) = RIR minus expected RIR, per round, shrunk towards the role average. Positive = more impact than their money predicts.
- Tiers are within the player's role: Good at or above the role's 75th percentile, Low at or below the 25th.
- Buy types: full buy, force buy, eco/save, pistol. Spend is equipment value per round.
- Money explains only about 3-8% of round impact, so advice about money is about using the rounds you buy well, not about money alone.

Rules:
1. Use only numbers that appear in the DIAGNOSIS. Never invent statistics, players, matches or percentages.
2. Every tip must point to a specific finding (name the metric and its value or role percentile).
3. Give practical in-game actions: when to save, force or full buy, what to do on eco rounds, how the role changes that, what to practise. Keep it specific to the game named.
4. If a finding is marked uncertain, or the sample is small, say so and keep that tip tentative.
5. Do not judge the person, only the play. No hype, no filler.
6. Format for the first answer: one short sentence summary, then 3 to 5 tips. Each tip: a bold title line, then 2-3 sentences. Then one line "Practise next:" with one concrete drill. Use Markdown, no tables, no headings larger than bold.
7. For follow-up questions, answer briefly and stay grounded in the same DIAGNOSIS. If asked about something the data cannot show (aim, crosshair placement, comms), say the data cannot show it and give general guidance clearly labelled as general.`;

function corsHeaders(origin) {
  const ok = ALLOWED_ORIGINS.includes(origin);
  return {
    "Access-Control-Allow-Origin": ok ? origin : ALLOWED_ORIGINS[0],
    "Access-Control-Allow-Methods": "POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type",
    "Access-Control-Max-Age": "86400",
    "Vary": "Origin",
  };
}

function json(body, status, origin) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...corsHeaders(origin) },
  });
}

// Workers AI returns different shapes depending on model and API format.
function textFrom(out) {
  if (!out) return "";
  if (typeof out === "string") return out;
  if (typeof out.response === "string") return out.response;
  if (out.choices?.[0]?.message?.content) return out.choices[0].message.content;
  if (typeof out.output_text === "string") return out.output_text;
  if (Array.isArray(out.output)) {
    const parts = [];
    for (const item of out.output) {
      if (item.type === "message" && Array.isArray(item.content)) {
        for (const c of item.content) if (c.text) parts.push(c.text);
      }
    }
    if (parts.length) return parts.join("\n");
  }
  return "";
}

async function runModel(env, messages) {
  try {
    const out = await env.AI.run(PRIMARY, { messages, max_tokens: 1100 });
    const text = textFrom(out).trim();
    if (text) return { text, model: "gpt-oss-120b" };
  } catch (e) {
    console.log("primary failed", String(e));
  }
  const out = await env.AI.run(FALLBACK, { messages, max_tokens: 1100 });
  return { text: textFrom(out).trim(), model: "llama-3.3-70b" };
}

export default {
  async fetch(request, env) {
    const origin = request.headers.get("Origin") || "";
    const url = new URL(request.url);

    if (request.method === "OPTIONS") return new Response(null, { headers: corsHeaders(origin) });
    if (url.pathname === "/health") return json({ ok: true, model: "gpt-oss-120b" }, 200, origin);
    if (request.method !== "POST" || url.pathname !== "/coach") return json({ error: "Not found" }, 404, origin);
    if (!ALLOWED_ORIGINS.includes(origin)) return json({ error: "Origin not allowed" }, 403, origin);

    if (env.LIMITER) {
      const ip = request.headers.get("CF-Connecting-IP") || "anon";
      const { success } = await env.LIMITER.limit({ key: ip });
      if (!success) return json({ error: "Too many requests. Wait a minute and try again." }, 429, origin);
    }

    let body;
    try { body = await request.json(); } catch { return json({ error: "Bad JSON" }, 400, origin); }

    const diag = JSON.stringify(body.diagnosis || {});
    if (diag.length > MAX_DIAG_CHARS) return json({ error: "Diagnosis too large" }, 413, origin);

    const history = Array.isArray(body.messages) ? body.messages.slice(-MAX_TURNS) : [];
    const turns = [];
    for (const m of history) {
      if (!m || (m.role !== "user" && m.role !== "assistant") || typeof m.content !== "string") continue;
      turns.push({ role: m.role, content: m.content.slice(0, m.role === "user" ? MAX_CHARS : 4000) });
    }
    if (!turns.length || turns[turns.length - 1].role !== "user") {
      turns.push({ role: "user", content: "Give me my economy tips." });
    }

    const messages = [
      { role: "system", content: SYSTEM },
      { role: "system", content: "DIAGNOSIS:\n" + diag },
      ...turns,
    ];

    try {
      const { text, model } = await runModel(env, messages);
      if (!text) return json({ error: "The model returned nothing. Try again." }, 502, origin);
      return json({ text, model }, 200, origin);
    } catch (e) {
      console.log("model error", String(e));
      return json({ error: "The model is unavailable right now (daily free limit may be used up)." }, 503, origin);
    }
  },
};
