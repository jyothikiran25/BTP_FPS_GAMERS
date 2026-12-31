// Economy coach: rule-based diagnosis from the analysis data, then advice
// written by gpt-oss-120b through the Cloudflare Worker in /coach-worker.
{
  // The server address comes from coach-config.json, which coach-worker/setup.mjs fills in.
  // Empty = rule tips only.
  let WORKER_URL = "";
  const configReady = fetch("coach-config.json", { cache: "no-store" }).then((r) => (r.ok ? r.json() : {}))
    .then((c) => { WORKER_URL = c.worker_url || ""; }).catch(() => {});

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fmt = (x, d = 2) => (x == null || Number.isNaN(x) ? "–" : (x > 0 ? "+" : "") + Number(x).toFixed(d));
  const GAME_NAME = { csgo: "CS:GO", cs2: "CS2", valorant: "VALORANT" };
  const store = {
    get(k) { try { return localStorage.getItem("coach." + k); } catch { return null; } },
    set(k, v) { try { localStorage.setItem("coach." + k, v); } catch { /* storage off */ } },
  };

  const state = { game: store.get("game") || "csgo", data: {}, roleStats: null, player: null, diag: null, mode: "pro", messages: [], busy: false };

  // ---------- statistics helpers ----------
  const sorted = (a) => a.filter((v) => v != null && !Number.isNaN(v)).sort((x, y) => x - y);
  function q(arr, p) { if (!arr.length) return null; const i = (arr.length - 1) * p, lo = Math.floor(i), hi = Math.ceil(i); return arr[lo] + (arr[hi] - arr[lo]) * (i - lo); }
  function pct(v, arr) { if (v == null || !arr.length) return null; let below = 0, eq = 0; for (const x of arr) { if (x < v) below++; else if (x === v) eq++; } return Math.round(100 * (below + eq / 2) / arr.length); }

  const METRICS = ["es", "ee", "eef", "eee", "eeo", "fb", "fo", "eb", "sp", "ipk", "fc"];
  function buildRoleStats(d) {
    const by = {};
    for (const p of d.players) {
      const r = (by[p.r] ||= {});
      for (const m of METRICS) (r[m] ||= []).push(p[m]);
    }
    for (const r of Object.values(by)) for (const m of METRICS) r[m] = sorted(r[m]);
    return by;
  }
  const baseline = (d, role, buy) => d.buytype.find((b) => b.main_role === role && b.own_buy === buy);
  const an = (w) => (/^[AEIOU]/.test(w) ? "an " : "a ") + w;
  const ordinal = (n) => n + (n % 10 === 1 && n % 100 !== 11 ? "st" : n % 10 === 2 && n % 100 !== 12 ? "nd" : n % 10 === 3 && n % 100 !== 13 ? "rd" : "th");

  // ---------- diagnosis for a player in the dataset ----------
  function diagnosePro(p, d, rs) {
    const S = rs[p.r], role = p.r, rl = role + "s";
    const n = { full: Math.round(p.rd * p.fb / 100), force: Math.round(p.rd * p.fo / 100), eco: Math.round(p.rd * p.eb / 100) };
    const buys = { full: { v: p.eef, arr: S.eef, label: "Full buys" }, force: { v: p.eeo, arr: S.eeo, label: "Force buys" }, eco: { v: p.eee, arr: S.eee, label: "Eco rounds" } };
    for (const [k, b] of Object.entries(buys)) { b.p = pct(b.v, b.arr); b.med = q(b.arr, .5); b.p25 = q(b.arr, .25); b.p75 = q(b.arr, .75); b.n = n[k]; b.unc = n[k] < 120; }
    const mix = { fb: { v: p.fb, p: pct(p.fb, S.fb), med: q(S.fb, .5) }, fo: { v: p.fo, p: pct(p.fo, S.fo), med: q(S.fo, .5) }, eb: { v: p.eb, p: pct(p.eb, S.eb), med: q(S.eb, .5) } };
    const ipkP = pct(p.ipk, S.ipk), spP = pct(p.sp, S.sp);
    const F = [];
    const add = (id, kind, title, text, unc = false) => F.push({ id, kind, title, text, uncertain: unc });

    const sigUnc = p.sig === "not distinguishable";
    add("overall", p.tier === "Low" ? "bad" : p.tier === "Good" ? "good" : "note",
      `${p.tier} efficiency for ${an(role)}`,
      `${fmt(p.es)} win-% points per round above what the money predicts (shrunk), ${ordinal(p.pct)} percentile among ${S.es.length} ${rl}. Role middle half: ${fmt(q(S.es, .25))} to ${fmt(q(S.es, .75))}.` + (sigUnc ? " The 95% interval includes zero, so the difference from expected is not certain." : ` The 95% interval (${fmt(p.lo)} to ${fmt(p.hi)}) is ${p.sig.startsWith("above") ? "above" : "below"} zero.`), sigUnc);

    for (const [k, b] of Object.entries(buys)) {
      if (b.p <= 25) add("buy_" + k + "_low", "bad", `${b.label} are a weak spot`, `${fmt(b.v)} per round on ${b.label.toLowerCase()}, ${ordinal(b.p)} percentile of ${rl} (role median ${fmt(b.med)}). Based on about ${b.n} rounds.`, b.unc);
      else if (b.p >= 75) add("buy_" + k + "_high", "good", `${b.label} are a strength`, `${fmt(b.v)} per round on ${b.label.toLowerCase()}, ${ordinal(b.p)} percentile of ${rl} (role median ${fmt(b.med)}). Based on about ${b.n} rounds.`, b.unc);
    }
    if (mix.fo.p >= 75 && buys.force.p < 50) add("force_often", "bad", "Forces often without the payoff", `Force-buys in ${p.fo}% of rounds (role median ${mix.fo.med.toFixed(1)}%), but force-buy efficiency is only ${ordinal(buys.force.p)} percentile.`, buys.force.unc);
    if (mix.fo.p <= 25 && buys.force.p >= 75) add("force_rare_good", "note", "Rarely forces, but forces well", `Force-buys in only ${p.fo}% of rounds (role median ${mix.fo.med.toFixed(1)}%) while force efficiency is ${ordinal(buys.force.p)} percentile.`, buys.force.unc);
    if (mix.eb.p >= 75 && buys.eco.p < 50) add("eco_often", "bad", "Many eco rounds, little from them", `Saves in ${p.eb}% of rounds (role median ${mix.eb.med.toFixed(1)}%) with eco efficiency at the ${ordinal(buys.eco.p)} percentile.`, buys.eco.unc);
    if (mix.fb.p <= 25) add("full_rare", "note", "Fewer full buys than most " + rl, `Full-buys in ${p.fb}% of rounds (role median ${mix.fb.med.toFixed(1)}%). This is often the team's economy rather than the player's choice.`);
    if (ipkP <= 25) add("ipk_low", "bad", "Low impact for the money spent", `${p.ipk.toFixed(2)} win-% points per $1,000 of equipment, ${ordinal(ipkP)} percentile of ${rl}.`);
    else if (ipkP >= 75) add("ipk_high", "good", "High impact for the money spent", `${p.ipk.toFixed(2)} win-% points per $1,000 of equipment, ${ordinal(ipkP)} percentile of ${rl}.`);
    if (spP >= 75 && ipkP < 50) add("spend_high", "bad", "Spends more than most " + rl, `Average spend $${Math.round(p.sp)} per round (${ordinal(spP)} percentile) with impact per $1,000 at the ${ordinal(ipkP)} percentile.`);
    if (p.fc != null && p.fc <= -8) add("form_down", "note", "Recent form is below their average", `Skill index over the last matches is ${Math.abs(p.fc).toFixed(1)} points below their ${p.sw}-match average of ${p.sa}. Trend: ${p.tr || "unknown"}; after correcting for testing many players this is ${p.tq != null && p.tq < .1 ? "significant" : "not significant"}.`, !(p.tq != null && p.tq < .1));
    if (p.fc != null && p.fc >= 8) add("form_up", "good", "Recent form is above their average", `Skill index over the last matches is ${p.fc.toFixed(1)} points above their ${p.sw}-match average of ${p.sa}.`);
    if (!F.some((f) => f.kind === "bad")) {
      const worst = Object.entries(buys).sort((a, b) => a[1].p - b[1].p)[0];
      add("relative_weak_" + worst[0], "note", `Relative weak spot: ${worst[1].label.toLowerCase()}`, `No buy type is in the bottom quarter. The lowest is ${worst[1].label.toLowerCase()} at the ${ordinal(worst[1].p)} percentile of ${rl} (${fmt(worst[1].v)} per round).`, worst[1].unc);
    }
    const order = { bad: 0, note: 1, good: 2 };
    F.sort((a, b) => (a.id === "overall" ? -1 : b.id === "overall" ? 1 : order[a.kind] - order[b.kind]));

    const roleBuy = {};
    for (const k of ["full", "force", "eco", "pistol"]) { const b = baseline(d, role, k); if (b) roleBuy[k] = { role_win_pct: +b.win_pct.toFixed(1), role_mean_spend: Math.round(b.mean_spend), role_ee: +(b.mean_rir - b.mean_expected).toFixed(2) }; }

    return {
      card: { buys, mix },
      llm: {
        game: GAME_NAME[d.game], source: "player in the research dataset",
        player: { name: p.n.trim(), role, in_game_leader: !!p.igl, matches: p.m, rounds: p.rd, win_pct: p.w, period: `${p.d0} to ${p.d1}` },
        efficiency: { ee_per_round_shrunk: p.es, ci95: [p.lo, p.hi], tier: p.tier, role_percentile: p.pct, significance: p.sig, role_p25: +q(S.es, .25).toFixed(2), role_p75: +q(S.es, .75).toFixed(2), players_in_role: S.es.length },
        by_buy_type: Object.fromEntries(Object.entries(buys).map(([k, b]) => [k, { ee_per_round: b.v, role_percentile: b.p, role_median: +b.med.toFixed(2), approx_rounds: b.n, small_sample: b.unc }])),
        buy_mix_pct: { full: p.fb, force: p.fo, eco: p.eb, role_median_full: +mix.fb.med.toFixed(1), role_median_force: +mix.fo.med.toFixed(1), role_median_eco: +mix.eb.med.toFixed(1) },
        spend: { mean_spend: p.sp, spend_role_percentile: spP, impact_per_1000: p.ipk, impact_per_1000_role_percentile: ipkP },
        form: { skill_avg_last_window: p.sa, matches_in_window: p.sw, skill_level: p.lvl, recent_form_change: p.fc, trend: p.tr, trend_fdr_q: p.tq },
        role_baseline_by_buy: roleBuy,
        findings: F.map(({ id, kind, title, text, uncertain }) => ({ id, kind, title, text, uncertain })),
      },
      findings: F,
    };
  }

  // ---------- diagnosis from the player's own numbers ----------
  const BUYS = [["full", "Full buy"], ["force", "Force buy"], ["eco", "Eco / save"], ["pistol", "Pistol"]];
  function diagnoseMe(input, d, rs) {
    const role = input.role, S = rs[role], rl = role + "s";
    const total = BUYS.reduce((s, [k]) => s + input[k].n, 0) || 1;
    const F = [], buys = {};
    const add = (id, kind, title, text, unc = false) => F.push({ id, kind, title, text, uncertain: unc });
    for (const [k, label] of BUYS) {
      const { n, w } = input[k], b = baseline(d, role, k);
      if (!b) continue;
      const base = b.win_pct / 100, mine = n ? w / n : null;
      const se = Math.sqrt(base * (1 - base) / Math.max(n, 1));
      buys[k] = { label, n, w, mine, base, lo: Math.max(0, base - 1.96 * se), hi: Math.min(1, base + 1.96 * se) };
      if (n < 5) continue;
      const diff = (mine - base) * 100, unc = n < 15;
      if (mine < base - 1.96 * se) add("me_" + k + "_low", "bad", `${label} rounds win less than ${rl} usually do`, `You won ${w} of ${n} (${(mine * 100).toFixed(0)}%). ${rl} in the dataset win ${b.win_pct.toFixed(0)}% of their ${label.toLowerCase()} rounds, ${Math.abs(diff).toFixed(0)} points more.`, unc);
      else if (mine > base + 1.96 * se) add("me_" + k + "_high", "good", `${label} rounds are a strength`, `You won ${w} of ${n} (${(mine * 100).toFixed(0)}%) against ${b.win_pct.toFixed(0)}% for ${rl} in the dataset.`, unc);
      else add("me_" + k + "_ok", "note", `${label} rounds are about normal`, `You won ${w} of ${n} (${(mine * 100).toFixed(0)}%); ${rl} win ${b.win_pct.toFixed(0)}%. With ${n} rounds the gap is within chance.`, true);
    }
    const share = (k) => 100 * input[k].n / total;
    const fo = share("force"), fb = share("full"), eb = share("eco");
    const foMed = q(S.fo, .5), fbMed = q(S.fb, .5), ebMed = q(S.eb, .5);
    if (fo > q(S.fo, .75)) add("me_force_often", "bad", "You force-buy often", `${fo.toFixed(0)}% of your rounds are force buys; most ${rl} force in about ${foMed.toFixed(0)}%.`);
    if (eb > q(S.eb, .75)) add("me_eco_often", "note", "You save often", `${eb.toFixed(0)}% of your rounds are ecos; most ${rl} save in about ${ebMed.toFixed(0)}%.`);
    if (fb < q(S.fb, .25)) add("me_full_rare", "bad", "Few full-buy rounds", `Only ${fb.toFixed(0)}% of your rounds are full buys; most ${rl} full-buy in about ${fbMed.toFixed(0)}%. Forcing or buying out of sync with the team usually causes this.`);
    const spP = input.extra ? null : pct(input.spend, S.sp); // Riot data has loadout value, not money spent, so no spend comparison
    if (spP != null && (spP >= 85 || spP <= 15)) add("me_spend", "note", spP >= 85 ? "High average spend" : "Low average spend", `$${input.spend} per round is at the ${ordinal(spP)} percentile of ${rl} in the dataset (median $${Math.round(q(S.sp, .5))}).`);
    const X = input.extra;
    if (X) {
      const e = X.by_buy.eco, f = X.by_buy.full;
      if (e && e.rounds >= 8) add("me_eco_kills", e.kills / e.rounds >= 0.5 ? "good" : "note", "What you get from eco rounds", `${e.kills} kills and ${e.deaths} deaths in ${e.rounds} eco rounds (${(e.kills / e.rounds).toFixed(2)} kills per eco). Every eco kill takes a weapon off the enemy and is the cheapest way back into a full buy.`, e.rounds < 15);
      if (f && f.rounds >= 10) add("me_full_kd", f.kills >= f.deaths ? "good" : "bad", f.kills >= f.deaths ? "Full buys convert into kills" : "You trade down on full buys", `${f.kills} kills and ${f.deaths} deaths in ${f.rounds} full-buy rounds. Full buys are where the money is meant to turn into rounds.`, f.rounds < 20);
      if (X.lost_buy_rounds >= 6) add("me_saves", X.saved / X.lost_buy_rounds >= 0.2 ? "note" : "bad", "Keeping your gun in lost rounds", `In ${X.lost_buy_rounds} lost rounds where you had $3000+ of gear, you survived and kept it ${X.saved} times. Saving a lost round's weapon helps the next buy.`, X.lost_buy_rounds < 12);
      if (X.fk + X.fd >= 8) add("me_openings", X.fk >= X.fd ? "good" : "note", "Opening duels", `You got the first kill of the round ${X.fk} times and died first ${X.fd} times. A first death on a full buy wastes the most money.`);
    }
    if (total < 60) add("me_small", "note", "Small sample", `${total} rounds is not much. Add more matches before trusting the gaps above.`, true);
    const order = { bad: 0, note: 1, good: 2 };
    F.sort((a, b) => order[a.kind] - order[b.kind]);
    return {
      card: { own: buys, mix: { fb, fo, eb, fbMed, foMed, ebMed } },
      llm: {
        game: GAME_NAME[d.game], source: X ? "the user's last competitive matches fetched by Riot ID (buy type per round from team loadout, same rule as the research data; win rate by buy type; no efficiency model)" : "the user's own recent matches (self-reported counts, win rate by buy type; no efficiency model)",
        player: { role, rounds: total, mean_spend: input.spend },
        by_buy_type: Object.fromEntries(Object.entries(buys).map(([k, b]) => [k, { rounds: b.n, won: b.w, win_pct: b.mine == null ? null : +(b.mine * 100).toFixed(1), role_win_pct: +(b.base * 100).toFixed(1), chance_range_pct: [+(b.lo * 100).toFixed(0), +(b.hi * 100).toFixed(0)] }])),
        buy_mix_pct: { full: +fb.toFixed(1), force: +fo.toFixed(1), eco: +eb.toFixed(1), role_median_full: +fbMed.toFixed(1), role_median_force: +foMed.toFixed(1), role_median_eco: +ebMed.toFixed(1) },
        ...(X ? { from_riot_matches: { matches: X.matches, agents: X.agents, kills_deaths_by_buy: X.by_buy, lost_rounds_with_3000_gear: X.lost_buy_rounds, gear_kept_in_those: X.saved, first_kills: X.fk, first_deaths: X.fd } } : {}),
        findings: F.map(({ id, kind, title, text, uncertain }) => ({ id, kind, title, text, uncertain })),
      },
      findings: F,
    };
  }

  // ---------- drawing ----------
  function trackRow(label, sub, v, shown, band, med, domain, cls) {
    const [a, b] = domain, x = (t) => Math.max(0, Math.min(100, 100 * (t - a) / (b - a)));
    const zero = a < 0 && b > 0 ? `<i class="zero" style="left:${x(0)}%"></i>` : "";
    return `<div class="row"><div class="k">${esc(label)}<small>${esc(sub)}</small></div>
      <div class="track" role="img" aria-label="${esc(label)}: ${esc(shown)}">${zero}<i class="band" style="left:${x(band[0])}%;width:${Math.max(1, x(band[1]) - x(band[0]))}%"></i><i class="med" style="left:${x(med)}%"></i><i class="dot ${cls}" style="left:${x(v)}%"></i></div>
      <div class="v">${esc(shown)}</div></div>`;
  }
  function stack(parts) {
    return `<div class="stack">${parts.filter((p) => p.v > 0).map((p) => `<i class="${p.c}" style="width:${p.v}%" title="${esc(p.n)} ${p.v.toFixed(0)}%">${p.v >= 12 ? esc(p.n) + " " + p.v.toFixed(0) + "%" : ""}</i>`).join("")}</div>`;
  }
  function drawCardPro(p, dg) {
    const { buys, mix } = dg.card;
    $("c-name").textContent = p.n.trim();
    $("c-sub").textContent = `${p.r}${p.igl ? ", in-game leader" : ""}${p.t ? " · " + p.t : ""} · ${p.m} matches, ${p.rd} rounds`;
    const t = $("c-tier"); t.textContent = p.tier + " for the role"; t.className = "tier " + p.tier;
    const all = Object.values(buys).flatMap((b) => [q(b.arr, .05), q(b.arr, .95), b.v]);
    const dom = [Math.min(...all) - .3, Math.max(...all) + .3];
    $("c-rows").innerHTML = Object.values(buys).map((b) => trackRow(b.label, `${ordinal(b.p)} pct · ~${b.n} rds`, b.v, b.v.toFixed(2), [b.p25, b.p75], b.med, dom, b.p >= 75 ? "hi" : b.p <= 25 ? "lo" : "")).join("");
    const other = (x) => Math.max(0, 100 - x.fb - x.fo - x.eb);
    $("c-mix").innerHTML = `<div class="mix-row"><span>Buy mix</span>${stack([{ c: "f", n: "Full", v: mix.fb.v }, { c: "o", n: "Force", v: mix.fo.v }, { c: "e", n: "Eco", v: mix.eb.v }, { c: "p", n: "Pistol", v: other({ fb: mix.fb.v, fo: mix.fo.v, eb: mix.eb.v }) }])}</div>
      <div class="mix-row"><span>Role median</span>${stack([{ c: "f", n: "Full", v: mix.fb.med }, { c: "o", n: "Force", v: mix.fo.med }, { c: "e", n: "Eco", v: mix.eb.med }, { c: "p", n: "Pistol", v: other({ fb: mix.fb.med, fo: mix.fo.med, eb: mix.eb.med }) }])}</div>`;
    $("c-note").textContent = `Efficiency per round in win-% points above what the money predicts. Grey box: middle half of ${p.r}s, line: role median, dashed: zero. ${GAME_NAME[state.game]}, ${p.d0} to ${p.d1}.`;
  }
  function drawCardMe(input, dg) {
    const { own, mix } = dg.card;
    $("c-name").textContent = input.name || "Your matches";
    const total = BUYS.reduce((s, [k]) => s + input[k].n, 0);
    $("c-sub").textContent = input.extra ? `${input.role} · ${input.extra.matches.length} matches, ${total} rounds · mostly ${input.extra.agents[0]}` : `${input.role} · ${total} rounds · $${input.spend} average spend`;
    const t = $("c-tier"); t.textContent = input.extra ? "Riot ID" : "Self-check"; t.className = "tier Average";
    $("c-rows").innerHTML = Object.values(own).map((b) => b.n ? trackRow(b.label, `${b.w}/${b.n} won`, b.mine * 100, (b.mine * 100).toFixed(0) + "%", [b.lo * 100, b.hi * 100], b.base * 100, [0, 100], b.mine < b.lo ? "lo" : b.mine > b.hi ? "hi" : "") : "").join("");
    const other = (a, b, c) => Math.max(0, 100 - a - b - c);
    $("c-mix").innerHTML = `<div class="mix-row"><span>Your buys</span>${stack([{ c: "f", n: "Full", v: mix.fb }, { c: "o", n: "Force", v: mix.fo }, { c: "e", n: "Eco", v: mix.eb }, { c: "p", n: "Pistol", v: other(mix.fb, mix.fo, mix.eb) }])}</div>
      <div class="mix-row"><span>Role median</span>${stack([{ c: "f", n: "Full", v: mix.fbMed }, { c: "o", n: "Force", v: mix.foMed }, { c: "e", n: "Eco", v: mix.ebMed }, { c: "p", n: "Pistol", v: other(mix.fbMed, mix.foMed, mix.ebMed) }])}</div>`;
    $("c-note").textContent = `Win rate on each buy. Line: how often ${input.role}s in the dataset win that buy. Grey box: the range your number could fall in by chance with this many rounds.`;
  }
  function drawFindings(F) {
    $("flist").innerHTML = F.map((f) => `<li class="${f.kind}"><b>${esc(f.title)}${f.uncertain ? '<span class="unc">uncertain</span>' : ""}</b>${esc(f.text)}</li>`).join("");
  }

  // ---------- rule tips used when the model is not reachable ----------
  const RULE_TIPS = {
    buy_force_low: ["Make force buys count", "Force with a plan: stack a site or play for picks together, and buy armour plus utility before an upgraded pistol. If the team can't force together, save so the next full buy is complete."],
    buy_eco_low: ["Play ecos for damage and information", "On a save, group up for a stack or a close-angle retake, aim to trade, and pick up a dropped rifle. Avoid dying alone at long range, which gives the enemy a free kill reward."],
    buy_full_low: ["Get more from full buys", "Full buys are where most rounds are won. Review a few lost full-buy rounds: whether you used your utility, whether you were traded, and whether you took duels your role should leave to others."],
    force_often: ["Force less often", "You force more than most players in your role without getting more from it. Before forcing, check the team's money for the next round. Save unless a loss would still leave a full buy afterwards."],
    eco_often: ["Fewer, better ecos", "Coordinate saves with the team so you don't save alone while others buy, and when you do save, play for kills that win the weapon back."],
    ipk_low: ["Turn equipment into impact", "Low impact per $1,000 means the gear isn't paying off. Spend on what your role uses (utility for supports, the AWP only when it can hold an angle) and avoid buying a gun you hand over on the first contact."],
    spend_high: ["Check what you buy", "You spend more than most players in your role. Drop extras that do not change your round, and use the money to drop a teammate a rifle."],
    full_rare: ["Buy with the team", "Few full buys usually means the team's buys are out of sync. Agree on buy calls so everyone saves and buys together."],
    relative_weak_eco: ["Small gains on ecos", "Save together with the team, stack close angles and play for trades and a weapon, not long-range duels."],
    relative_weak_force: ["Small gains on force buys", "Force only with the whole team and a single plan, armour before gun upgrades."],
    relative_weak_full: ["Small gains on full buys", "Use all utility and make sure your deaths are traded."],
    form_down: ["Recent dip", "Recent matches are below your average. Look at whether it is the same buy type every time before changing your habits."],
    me_force_low: ["Make force buys count", "Force with the team and a plan, buy armour first, and save if the team cannot force together."],
    me_eco_low: ["Play ecos together", "Stack, trade, and aim to win back a weapon rather than taking long-range duels alone."],
    me_full_low: ["Win the full buys", "Review lost full-buy rounds for unused utility and untraded deaths."],
    me_pistol_low: ["Pistol rounds", "Agree on a pistol-round plan with the team and practise first-bullet accuracy with your pistol."],
    me_force_often: ["Force less", "Check the next round's money before forcing. Saving together usually gives a stronger full buy."],
    me_full_rare: ["Sync buys", "Agree on buy calls with your team so full buys happen together."],
  };
  function ruleTips(F) {
    const out = F.filter((f) => RULE_TIPS[f.id]).slice(0, 4).map((f) => `**${RULE_TIPS[f.id][0]}**\n${f.text} ${RULE_TIPS[f.id][1]}`);
    if (!out.length) out.push("**Keep doing what works**\nNo clear weak spot in the bottom quarter of the role. Use the strengths listed on the left as your default plan, and look at the lowest buy type for small gains.");
    return out.join("\n\n");
  }

  // Answers to a typed question when the model is offline: pick the topic, then
  // combine the player's own number for it with role-specific habits.
  const TOPICS = [
    ["eco", /\b(eco|save|saving|saves|broke|pistols? only)\b/i],
    ["force", /\bforc/i],
    ["full", /\b(full|rifle|gun round|buy round)\b/i],
    ["pistol", /\bpistol round/i],
    ["weak", /\b(weak|weakest|worst|explain|why)\b/i],
    ["practice", /\b(practi[cs]e|drill|train|improve|routine)\b/i],
    ["spend", /\b(spend|money|cost|expensive|drop)\b/i],
  ];
  const ROLE_HABITS = {
    eco: {
      "AWPer": "Keep the AWP alive when a round is lost; a saved AWP is worth more than one more kill. On your own ecos, play a close angle with a pistol where a pick can win you a rifle.",
      "Entry Fragger": "On ecos, entry together with a teammate so your death is traded, and rush a site to catch rotations with pistols at close range.",
      "Support": "Buy one smoke or flash if it lets the team take a close fight; utility on ecos turns 1v1 pistol duels into trades.",
      "Lurker": "An eco lurk can catch rotators from behind for a weapon. Pick isolated players, not groups.",
      "Anchor": "Stack with a teammate on close angles and play for damage and a weapon pick-up, not for holding the site alone.",
      "Duelist": "Use your free or cheap abilities to take close duels; aim to win a rifle off the first kill.",
      "Initiator": "Buy the cheapest info ability so the team knows where to stack; information makes eco fights fair.",
      "Controller": "A single smoke to cut a long angle lets the team fight at pistol range.",
      "Sentinel": "Cheap traps or delays on the stack site buy time and make retakers walk into close fights.",
    },
    force: {
      "AWPer": "Don't force an AWP you can't afford to lose; force a rifle or SMG with armour instead.",
      "Entry Fragger": "On a force, entry first only if your team can trade; armour before the gun upgrade.",
      "Support": "Utility wins forces: one flash or smoke per player is often worth more than a gun upgrade.",
      "default": "Force only when the whole team forces, buy armour first, and agree on one aggressive plan.",
    },
    full: {
      "AWPer": "Hold one angle per round with a teammate covering your swing, and reposition after each kill.",
      "Support": "Throw utility for your entry before the fight starts; your full-buy value comes from enabling others.",
      "default": "Use all your utility, trade your teammates' deaths and avoid taking duels your role should leave to others.",
    },
  };
  function topicAnswer(text) {
    const L = state.diag.llm, role = L.player.role, rl = role + "s";
    const topic = (TOPICS.find(([, re]) => re.test(text)) || [])[0];
    if (!topic) return null;
    if (topic === "weak") {
      const w = state.diag.findings.find((f) => f.kind === "bad") || state.diag.findings.find((f) => f.id.startsWith("relative_weak")) || state.diag.findings[0];
      return `**${w.title}**\n${w.text} Efficiency is the impact a player adds to the team's chance of winning each round, minus what a model predicts from their money, loadout, side and score, compared only with players in the same role. A low number means the rounds of that type produce less than the money should buy; a percentile says where that sits among the role.` + (w.uncertain ? " This one is marked uncertain, so check it again after more matches." : "");
    }
    if (topic === "practice") {
      const weak = state.diag.findings.find((f) => f.kind === "bad") || state.diag.findings.find((f) => f.id.startsWith("relative_weak"));
      return `**Practise your weakest area**\n${weak ? weak.text : "No clear weak spot."} Review five rounds of that buy type from your last matches: was your death traded, did you use utility, and did you take a fight your role should leave to others? Fix one habit per week.`;
    }
    if (topic === "spend") {
      const sp = L.spend;
      return sp ? `**Spending**\nAverage spend is $${Math.round(sp.mean_spend)} per round (${ordinal(sp.spend_role_percentile)} percentile of ${rl}), and impact per $1,000 is at the ${ordinal(sp.impact_per_1000_role_percentile)} percentile. Buy what your role uses every round, and drop a rifle to a teammate when you have money spare instead of buying extras.`
        : `**Spending**\nYour average spend is $${L.player.mean_spend} per round. Buy what your role uses every round and drop teammates a rifle when you can.`;
    }
    const b = L.by_buy_type?.[topic];
    const habit = ROLE_HABITS[topic]?.[role] || ROLE_HABITS[topic]?.default || "";
    const name = { eco: "eco rounds", force: "force buys", full: "full buys", pistol: "pistol rounds" }[topic];
    let where = "";
    if (b && b.ee_per_round != null) where = `Your ${name}: ${fmt(b.ee_per_round)} per round, ${ordinal(b.role_percentile)} percentile of ${rl} (role median ${fmt(b.role_median)}), from about ${b.approx_rounds} rounds${b.small_sample ? ", a small sample" : ""}. `;
    else if (b && b.win_pct != null) where = `You won ${b.won} of ${b.rounds} ${name} (${b.win_pct}%); ${rl} in the dataset win ${b.role_win_pct}%. `;
    const base = L.role_baseline_by_buy?.[topic];
    if (base) where += `${rl} win ${base.role_win_pct}% of their ${name} on average, so `+ (topic === "eco" ? "the aim on an eco is damage, trades and a weapon, not always the round. " : "these are rounds the role is expected to convert. ");
    const eco = topic === "eco" ? "Raise eco efficiency by: saving together with the team, not alone; stacking one site or one close angle so fights happen at pistol range; playing for a trade; and taking the first rifle you can. Avoid long-range duels and dying alone, which hands the enemy kill money. " : "";
    return `**${name[0].toUpperCase() + name.slice(1)}**\n${where}${eco}${habit}`;
  }
  // ---------- markdown (escaped first, then a small set of marks) ----------
  function md(src) {
    const lines = esc(src).split(/\n/);
    let html = "", list = null;
    const inline = (s) => s.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>").replace(/(^|[^*])\*(?!\s)(.+?)\*/g, "$1<em>$2</em>").replace(/`(.+?)`/g, "<code>$1</code>");
    const close = () => { if (list) { html += `</${list}>`; list = null; } };
    let para = [];
    const flush = () => { if (para.length) { html += `<p>${inline(para.join(" "))}</p>`; para = []; } };
    for (const raw of lines) {
      const l = raw.trim();
      const ul = l.match(/^[-*•]\s+(.*)/), ol = l.match(/^\d+[.)]\s+(.*)/);
      if (ul || ol) { flush(); const t = ul ? "ul" : "ol"; if (list !== t) { close(); html += `<${t}>`; list = t; } html += `<li>${inline((ul || ol)[1])}</li>`; continue; }
      if (!l) { flush(); close(); continue; }
      close();
      const h = l.match(/^#{1,6}\s+(.*)/);
      if (h) { flush(); html += `<p><strong>${inline(h[1])}</strong></p>`; continue; }
      para.push(l);
    }
    flush(); close();
    return html;
  }

  // ---------- chat ----------
  function chips() {
    const role = state.diag?.llm.player.role || "player";
    const list = ["What should I practise this week?", `What should ${an(role)} do on eco rounds?`, "When should I force instead of save?", "Explain my weakest number"];
    $("chips").innerHTML = state.messages.length ? list.map((c) => `<button type="button">${esc(c)}</button>`).join("") : "";
  }
  function renderChat() {
    const chat = $("chat");
    if (!state.messages.length) chat.innerHTML = `<p class="empty">Press <b>Get tips</b> for advice on ${esc(state.diag?.llm.player.name || "these numbers")}, then ask follow-up questions.</p>`;
    else chat.innerHTML = state.messages.map((m) => m.role === "user" ? (m.hidden ? "" : `<p class="msg user">${esc(m.content)}</p>`) : `<div class="msg bot">${md(m.content)}</div>`).join("");
    if (state.busy) chat.insertAdjacentHTML("beforeend", `<p class="wait">Writing advice</p>`);
    $("send").textContent = state.messages.length ? "Ask" : "Get tips";
    $("msg").placeholder = state.messages.length ? "Ask a follow-up question" : "Or ask your own question first";
    $("send").disabled = state.busy || !state.diag;
    chips();
  }
  async function ask(text) {
    if (state.busy || !state.diag) return;
    const first = !state.messages.length;
    state.messages.push({ role: "user", content: text || "Give me my economy tips.", hidden: first && !text });
    state.busy = true; renderChat();
    await configReady;
    let reply, err;
    if (WORKER_URL) {
      try {
        const r = await fetch(WORKER_URL.replace(/\/$/, "") + "/coach", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ diagnosis: state.diag.llm, messages: state.messages.map(({ role, content }) => ({ role, content })) }),
        });
        const j = await r.json().catch(() => ({}));
        if (r.ok && j.text) { reply = j.text; $("model").textContent = j.model === "gpt-oss-120b" ? "gpt-oss-120b" : j.model + " (backup model)"; }
        else err = j.error || `The coach server answered ${r.status}.`;
      } catch { err = "Could not reach the coach server."; }
    } else err = "The AI coach is not connected yet.";
    if (!reply) {
      $("model").textContent = "rule-based tips";
      const topical = text ? topicAnswer(text) : null;
      if (topical) reply = topical + `\n\n*${err} This answer comes from fixed rules instead of the model.*`;
      else reply = first ? ruleTips(state.diag.findings) + `\n\n*${err} These tips come from fixed rules instead of the model.*` : `*${err} The rule-based answers cover eco, force, full buys, pistol rounds, spending and practice. Other questions need the model.*`;
    }
    state.messages.push({ role: "assistant", content: reply });
    state.busy = false; renderChat();
  }
  $("ask").addEventListener("submit", (e) => { e.preventDefault(); const v = $("msg").value.trim(); $("msg").value = ""; ask(v); });
  $("chips").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) ask(b.textContent); });

  // ---------- selection ----------
  function resetChat() { state.messages = []; $("model").textContent = WORKER_URL ? "gpt-oss-120b" : "rule-based tips"; renderChat(); }
  function selectPlayer(p) {
    const d = state.data[state.game];
    state.player = p;
    state.diag = diagnosePro(p, d, state.roleStats);
    drawCardPro(p, state.diag); drawFindings(state.diag.findings);
    $("q").value = p.n.trim(); store.set("player." + state.game, p.n.trim());
    resetChat();
  }

  // search list
  let hits = [], active = -1;
  function showResults() {
    const v = $("q").value.trim().toLowerCase(), d = state.data[state.game];
    const box = $("results");
    if (!d || !v) { box.hidden = true; $("q").setAttribute("aria-expanded", "false"); return; }
    hits = d.players.filter((p) => p.n.toLowerCase().includes(v)).sort((a, b) => (a.n.toLowerCase().startsWith(v) ? 0 : 1) - (b.n.toLowerCase().startsWith(v) ? 0 : 1) || b.rd - a.rd).slice(0, 10);
    active = -1;
    box.innerHTML = hits.length ? hits.map((p, i) => `<li role="option" id="opt${i}" data-i="${i}" aria-selected="false">${esc(p.n.trim())}<span>${esc(p.r)} · ${p.tier}</span></li>`).join("") : `<li aria-disabled="true">No player with that name</li>`;
    box.hidden = false; $("q").setAttribute("aria-expanded", "true");
  }
  $("q").addEventListener("input", showResults);
  $("q").addEventListener("keydown", (e) => {
    const box = $("results"); if (box.hidden || !hits.length) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); active = (active + (e.key === "ArrowDown" ? 1 : -1) + hits.length) % hits.length; [...box.children].forEach((li, i) => li.setAttribute("aria-selected", i === active)); $("q").setAttribute("aria-activedescendant", "opt" + active); }
    else if (e.key === "Enter") { e.preventDefault(); selectPlayer(hits[Math.max(active, 0)]); box.hidden = true; }
    else if (e.key === "Escape") box.hidden = true;
  });
  $("results").addEventListener("click", (e) => { const li = e.target.closest("li[data-i]"); if (li) { selectPlayer(hits[+li.dataset.i]); $("results").hidden = true; } });
  document.addEventListener("click", (e) => { if (!e.target.closest(".search")) $("results").hidden = true; });

  // own-matches form
  const DEFAULT_ME = { full: [62, 33], force: [18, 6], eco: [24, 3], pistol: [8, 4] };
  function buildMeForm() {
    const d = state.data[state.game];
    const roles = Object.keys(state.roleStats).sort();
    const sel = $("me-role"), prev = sel.value;
    sel.innerHTML = roles.map((r) => `<option>${esc(r)}</option>`).join("");
    if (roles.includes(prev)) sel.value = prev;
    if (!$("me-rows").children.length) $("me-rows").innerHTML = BUYS.map(([k, l]) => `<tr><td>${l}</td><td><label class="sr" for="n-${k}">${l} rounds played</label><input id="n-${k}" type="number" min="0" max="999" inputmode="numeric" value="${DEFAULT_ME[k][0]}"></td><td><label class="sr" for="w-${k}">${l} rounds won</label><input id="w-${k}" type="number" min="0" max="999" inputmode="numeric" value="${DEFAULT_ME[k][1]}"></td></tr>`).join("");
    return d;
  }
  function readMe() {
    const v = (id) => Math.max(0, Math.round(+$(id).value || 0));
    const input = { role: $("me-role").value, spend: v("me-spend") };
    for (const [k] of BUYS) { const n = v("n-" + k); input[k] = { n, w: Math.min(n, v("w-" + k)) }; }
    return input;
  }
  function runMe(input) {
    const d = state.data[state.game];
    state.diag = diagnoseMe(input, d, state.roleStats);
    state.diag.llm.player.name = input.name || "your matches";
    drawCardMe(input, state.diag); drawFindings(state.diag.findings);
    resetChat();
  }
  $("pane-me").addEventListener("input", () => { state.riot = null; });
  $("pane-me").addEventListener("submit", (e) => {
    e.preventDefault();
    if (state.riot && state.game === "valorant") return runMe(state.riot);
    const input = readMe(), d = state.data[state.game];
    state.diag = diagnoseMe(input, d, state.roleStats);
    state.diag.llm.player.name = "your matches";
    drawCardMe(input, state.diag); drawFindings(state.diag.findings);
    resetChat();
  });

  // ---------- Riot ID lookup ----------
  const AGENT_ROLE = {};
  for (const [role, list] of Object.entries({
    Duelist: ["Jett", "Phoenix", "Reyna", "Raze", "Yoru", "Neon", "Iso", "Waylay"],
    Initiator: ["Sova", "Breach", "Skye", "KAY/O", "Fade", "Gekko", "Tejo"],
    Controller: ["Brimstone", "Viper", "Omen", "Astra", "Harbor", "Clove"],
    Sentinel: ["Killjoy", "Cypher", "Sage", "Chamber", "Deadlock", "Vyse", "Veto"],
  })) for (const a of list) AGENT_ROLE[a.toLowerCase()] = role;

  // Same rule as the research pipeline (valoskill.py): team loadout per player
  // under 1000 = eco, under 3000 = force, else full; rounds 1 and 13 are pistol rounds.
  const buyOf = (rd) => (rd.r === 0 || rd.r === 12 ? "pistol" : rd.own / 5 < 1000 ? "eco" : rd.own / 5 < 3000 ? "force" : "full");

  function fromRiot(j) {
    const by = { full: { n: 0, w: 0 }, force: { n: 0, w: 0 }, eco: { n: 0, w: 0 }, pistol: { n: 0, w: 0 } };
    const kd = { full: { rounds: 0, kills: 0, deaths: 0 }, force: { rounds: 0, kills: 0, deaths: 0 }, eco: { rounds: 0, kills: 0, deaths: 0 }, pistol: { rounds: 0, kills: 0, deaths: 0 } };
    const agentCount = {};
    let lo = 0, nr = 0, lost = 0, saved = 0, fk = 0, fd = 0;
    for (const m of j.matches) {
      agentCount[m.agent] = (agentCount[m.agent] || 0) + m.rounds.length;
      for (const rd of m.rounds) {
        const b = buyOf(rd);
        by[b].n++; by[b].w += rd.won;
        kd[b].rounds++; kd[b].kills += rd.k; kd[b].deaths += rd.d;
        lo += rd.lo; nr++; fk += rd.fk; fd += rd.fd;
        if (!rd.won && rd.lo >= 3000) { lost++; if (!rd.d) saved++; }
      }
    }
    const agents = Object.entries(agentCount).sort((a, b) => b[1] - a[1]).map(([a]) => a);
    const roleCount = {};
    for (const [a, c] of Object.entries(agentCount)) { const r = AGENT_ROLE[a.toLowerCase()]; if (r) roleCount[r] = (roleCount[r] || 0) + c; }
    const role = Object.entries(roleCount).sort((a, b) => b[1] - a[1])[0]?.[0] || "Duelist";
    return {
      name: j.riot_id, role, spend: Math.round(lo / Math.max(nr, 1)),
      full: by.full, force: by.force, eco: by.eco, pistol: by.pistol,
      extra: { matches: j.matches.map((m) => ({ map: m.map, agent: m.agent, won: m.won, score: m.score })), agents, by_buy: kd, lost_buy_rounds: lost, saved, fk, fd },
    };
  }
  function fillForm(input) {
    $("me-role").value = input.role; $("me-spend").value = input.spend;
    for (const [k] of BUYS) { $("n-" + k).value = input[k].n; $("w-" + k).value = input[k].w; }
  }
  async function riotGo() {
    const msg = $("riot-msg"), raw = $("riot-id").value.trim();
    const m = raw.match(/^(.{1,16})#([\p{L}\p{N}]{2,5})$/u);
    msg.classList.remove("riot-msg-err");
    if (!m) { msg.textContent = "Type your Riot ID with the tag, like Name#TAG."; msg.classList.add("riot-msg-err"); return; }
    await configReady;
    if (!WORKER_URL) { msg.textContent = "Riot ID lookup needs the coach server, which isn't connected yet. Type your counts below for now."; msg.classList.add("riot-msg-err"); return; }
    store.set("riot", raw); store.set("riot.region", $("riot-region").value);
    $("riot-go").disabled = true; msg.textContent = "Fetching your last 10 competitive matches. This can take up to 20 seconds.";
    try {
      const u = `${WORKER_URL.replace(/\/$/, "")}/valorant?name=${encodeURIComponent(m[1].trim())}&tag=${encodeURIComponent(m[2])}&region=${$("riot-region").value}`;
      const r = await fetch(u), j = await r.json().catch(() => ({}));
      if (!r.ok || !j.matches) throw new Error(j.error || `The server answered ${r.status}.`);
      const input = fromRiot(j);
      fillForm(input); state.riot = input; runMe(input);
      const n = BUYS.reduce((s, [k]) => s + input[k].n, 0);
      msg.textContent = `Read ${j.matches.length} matches, ${n} rounds. Role from your agents: ${input.role}. You can change the role or the counts below.`;
    } catch (e) { msg.textContent = e.message || "Could not fetch matches."; msg.classList.add("riot-msg-err"); }
    $("riot-go").disabled = false;
  }
  $("riot-go").addEventListener("click", riotGo);
  $("riot-id").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); riotGo(); } });
  $("riot-id").value = store.get("riot") || "";
  if (store.get("riot.region")) $("riot-region").value = store.get("riot.region");
  function showRiot() { const v = state.game === "valorant"; $("riot").hidden = !v; $("cs-note").hidden = v; }

  function setMode(m) {
    state.mode = m;
    $("tab-pro").setAttribute("aria-selected", m === "pro"); $("tab-me").setAttribute("aria-selected", m === "me");
    $("pane-pro").hidden = m !== "pro"; $("pane-me").hidden = m !== "me";
    if (m === "pro") { if (state.player) selectPlayer(state.player); }
    else { buildMeForm(); $("pane-me").requestSubmit(); }
  }
  $("tab-pro").addEventListener("click", () => setMode("pro"));
  $("tab-me").addEventListener("click", () => setMode("me"));

  // ---------- game switch and loading ----------
  async function loadGame(g) {
    state.game = g; store.set("game", g);
    document.querySelectorAll(".game button").forEach((b) => b.setAttribute("aria-checked", b.dataset.game === g));
    if (!state.data[g]) {
      $("c-name").textContent = "Loading " + GAME_NAME[g];
      const r = await fetch(`data/${g}.json`);
      state.data[g] = await r.json();
    }
    const d = state.data[g];
    state.roleStats = buildRoleStats(d);
    $("pro-hint").textContent = `${d.players.length.toLocaleString()} ${GAME_NAME[g]} players with at least 100 rounds${g === "valorant" ? ", shown under anonymous names" : ""}.`;
    $("me-rows").innerHTML = ""; buildMeForm(); state.riot = null; showRiot();
    const want = store.get("player." + g);
    const top = [...d.players].sort((a, b) => b.es - a.es);
    state.player = d.players.find((p) => p.n.trim() === want) || (g === "csgo" ? d.players.find((p) => p.n === "ZywOo") : null) || top[Math.floor(top.length * .8)];
    if (state.mode === "pro") selectPlayer(state.player); else $("pane-me").requestSubmit();
  }
  document.querySelectorAll(".game button").forEach((b) => b.addEventListener("click", () => loadGame(b.dataset.game)));

  configReady.then(() => { if (!state.messages.length) $("model").textContent = WORKER_URL ? "gpt-oss-120b" : "rule-based tips"; });
  loadGame(state.game).catch(() => { $("c-name").textContent = "Could not load the data"; $("c-sub").textContent = "Reload the page to try again."; });
}
