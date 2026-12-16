/* FPS economics site. Data in ./data is built from the repo CSVs by cross_game/build_site_data.py */
const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const C = { green: css('--green'), red: css('--red'), grey: css('--grey'), ink: css('--ink'), ink2: css('--ink-2'), line: '#1c1c1c', panel: css('--panel') };
const TIER = { Good: C.green, Average: '#5f5f5f', Low: C.red };
const ROLES = { csgo: ['Entry Fragger', 'AWPer', 'Support', 'Lurker', 'Anchor'], cs2: ['Entry Fragger', 'AWPer', 'Support', 'Lurker', 'Anchor'],
  valorant: ['Duelist', 'Initiator', 'Controller', 'Sentinel'] };
const GN = { csgo: 'CS:GO', cs2: 'CS2', valorant: 'VALORANT' };
const S = { game: 'csgo', data: {}, tl: {}, cross: null, charts: {}, sel: null };
const $ = s => document.querySelector(s);
const f = (x, d = 2, sign = false) => x == null || isNaN(x) ? '–' : (sign && x > 0 ? '+' : '') + Number(x).toFixed(d).replace('-', '−');
const n0 = x => x == null ? '–' : Number(x).toLocaleString('en-US');
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
const get = async u => (await fetch(u)).json();
const game = async g => S.data[g] ??= await get(`data/${g}.json`);
const timelines = async g => S.tl[g] ??= await get(`data/${g}_timelines.json`);
const cross = async () => S.cross ??= await get('data/cross.json');
const ord = n => n + (['th', 'st', 'nd', 'rd'][(n % 100 - 20) % 10] || ['th', 'st', 'nd', 'rd'][n % 100] || 'th');

/* charts are built when they scroll into view, so their entry animation is seen */
const seen = new Set(), pending = {};
const chartIO = new IntersectionObserver(es => es.forEach(e => { if (!e.isIntersecting) return; const id = e.target.id; seen.add(id); chartIO.unobserve(e.target);
  if (pending[id]) { S.charts[id]?.destroy(); S.charts[id] = new Chart(e.target, pending[id]); delete pending[id]; } }), { threshold: .25 });
function chart(id, cfg) {
  const el = document.getElementById(id); if (!el) return;
  if (seen.has(id) || reduced) { seen.add(id); S.charts[id]?.destroy(); S.charts[id] = new Chart(el, cfg); return; }
  pending[id] = cfg; chartIO.observe(el);
}
const opts = (extra = {}) => Object.assign({ responsive: true, maintainAspectRatio: false, animation: { duration: reduced ? 0 : 900, easing: 'easeOutQuart' },
  transitions: { resize: { animation: { duration: 0 } } },
  plugins: { legend: { display: false }, tooltip: { backgroundColor: '#000', borderColor: '#333', borderWidth: 1, padding: 9, cornerRadius: 2 } } }, extra);
const ax = (title, extra = {}) => Object.assign({ grid: { color: C.line, drawTicks: false }, border: { display: false },
  ticks: { color: C.ink2, padding: 6 }, title: { display: !!title, text: title, color: C.ink2 } }, extra);

/* things that animate once when they come into view (ledger bars, gun drawings) */
const io = new IntersectionObserver(es => es.forEach(e => { if (e.isIntersecting) { e.target.classList.add('in'); io.unobserve(e.target); } }), { threshold: .2 });
const watch = el => { if (!el) return; reduced ? el.classList.add('in') : io.observe(el); };

/* ================= intro: crosshair + round replay ================= */
function crosshair() {
  const hero = $('#hero'), xh = $('#xhair');
  if (reduced || !matchMedia('(hover: hover) and (pointer: fine)').matches) return;
  hero.addEventListener('mousemove', e => { const r = hero.getBoundingClientRect(); xh.style.transform = `translate(${e.clientX - r.left}px, ${e.clientY - r.top}px)`; hero.classList.add('aim'); });
  hero.addEventListener('mouseleave', () => hero.classList.remove('aim'));
  hero.addEventListener('mousedown', e => { const r = hero.getBoundingClientRect(), m = document.createElement('span'); m.className = 'hitmark';
    m.style.left = (e.clientX - r.left) + 'px'; m.style.top = (e.clientY - r.top) + 'px'; hero.appendChild(m); setTimeout(() => m.remove(), 350);
    xh.classList.add('fire'); setTimeout(() => xh.classList.remove('fire'), 100); });
}
function tracer(side) {
  if (reduced) return; const t = document.createElement('i'); t.className = 'tracer ' + (side === 'T' ? 't' : 'ct');
  t.style.top = (8 + Math.random() * 84) + '%'; $('#tracers').appendChild(t); setTimeout(() => t.remove(), 700);
}
async function replay() {
  const R = await get('data/round.json'), ev = R.events, feed = $('#feed'), clock = $('#r-clock');
  const pips = (el, alive) => { el.innerHTML = Array.from({ length: 5 }, (_, i) => `<i class="${i < alive ? '' : 'dead'}"></i>`).join(''); };
  const setWP = p => { $('#wp-ct').style.width = (100 * p).toFixed(1) + '%'; $('#wp-ct-lab').textContent = `ALGO ${f(100 * p, 1)}%`; $('#wp-t-lab').textContent = `OG ${f(100 - 100 * p, 1)}%`; };
  const plantT = ev.find(e => e.k === 'plant')?.t;
  const clk = t => { if (plantT != null && t >= plantT) { clock.classList.add('bomb'); return `0:${String(Math.floor(Math.max(0, 40 - (t - plantT)))).padStart(2, '0')}`; }
    clock.classList.remove('bomb'); const l = Math.max(0, 115 - t); return `${Math.floor(l / 60)}:${String(Math.floor(l % 60)).padStart(2, '0')}`; };
  const after = i => ev[i + 1] ? [ev[i + 1].ta, ev[i + 1].ca] : [ev[i].ta, ev[i].ca];
  const line = e => {
    const a = e.as === 'T' ? 'tt' : 'cc', v = e.as === 'T' ? 'cc' : 'tt', d = 100 * (e.p - e.pb);
    const what = e.k === 'kill' ? `<span class="${a}">${esc(e.a)}</span><span class="act">killed</span><span class="${v}">${esc(e.v)}</span>`
      : `<span class="${a}">${esc(e.a)}</span><span class="act">${e.k === 'plant' ? 'planted the bomb' : 'defused the bomb'}</span>`;
    return `<li class="${Math.abs(d) >= 10 ? 'big' : ''}"><span class="ts">${Math.floor(e.t / 60)}:${String(Math.floor(e.t % 60)).padStart(2, '0')}</span><span>${what}</span><span class="d ${d >= 0 ? 'up' : 'down'}">${f(d, 1, true)}</span></li>`;
  };
  let timer;
  const run = () => {
    clearTimeout(timer); feed.innerHTML = ''; pips($('#pips-t'), 5); pips($('#pips-ct'), 5); setWP(ev[0].p); clock.textContent = '1:55'; clock.classList.remove('bomb');
    if (reduced) { ev.slice(1).forEach(e => feed.insertAdjacentHTML('beforeend', line(e))); const [ta, ca] = after(ev.length - 1);
      pips($('#pips-t'), ta); pips($('#pips-ct'), ca); setWP(ev.at(-1).p); clock.textContent = clk(ev.at(-1).t); return; }
    let i = 1;
    const step = () => { const e = ev[i]; feed.insertAdjacentHTML('beforeend', line(e)); if (e.k === 'kill') tracer(e.as);
      if (Math.abs(e.p - e.pb) >= .1) { const rp = $('.replay'); rp.classList.remove('shake'); void rp.offsetWidth; rp.classList.add('shake'); }
      const [ta, ca] = after(i); pips($('#pips-t'), ta); pips($('#pips-ct'), ca); setWP(e.p); clock.textContent = clk(e.t);
      i++; if (i < ev.length) timer = setTimeout(step, Math.min(1800, Math.max(700, (ev[i].t - e.t) * 65))); };
    timer = setTimeout(step, 800);
  };
  $('#replay-btn').onclick = run; run();
}

/* ================= 1. action values ================= */
function ledger(d) {
  const w = d.impact_model.weights_win_prob_points_per_unit, g = k => w[k] || 0;
  const rows = [['Defusing the bomb', g('defused_spike')], ['Winning the opening duel', g('kills') + g('first_kill')], ['Planting the bomb', g('planted_spike')],
    ['A kill', g('kills')], ['A kill that trades a teammate', g('kills') + g('trades')], ['An assist', g('assists')], ['A utility assist', g('util_assists')],
    ['Losing the opening duel', g('deaths') + g('first_death')], ['Dying', g('deaths')]].filter(r => Math.abs(r[1]) >= .05).sort((a, b) => b[1] - a[1]);
  $('#ledger').innerHTML = `<div class="hd">Action</div><div class="hd" style="text-align:right;padding-right:8px">lowers the chance</div><div class="hd" style="padding-left:8px">raises the chance</div><div class="hd" style="text-align:right">points</div>` +
    rows.map(([k, v], i) => `<div class="row" style="--i:${i}"><div class="nm">${k}</div><div class="neg"><div class="bar-n" style="width:${v < 0 ? 100 * -v / 30 : 0}%"></div></div><div class="pos"><div class="bar-p" style="width:${v > 0 ? 100 * v / 30 : 0}%"></div></div><div class="val ${v >= 0 ? 'p' : 'n'}">${f(v, 1, true)}</div></div>`).join('');
  const k = g('kills'), dd = g('deaths');
  $('#price-note').textContent = `In ${GN[S.game]}, a kill adds ${f(k, 1)} percentage points to the team's chance of winning the round and dying takes away ${f(-dd, 1)}. The model built from these values picks the round winner with an out-of-fold AUC of ${f(d.impact_model.lpm_auc_oof, 3)}.`;
  $('#ledger-cap').textContent = `Change in round-win probability per action, ${GN[S.game]}, from ${n0(d.impact_model.team_rounds)} team-rounds. The opening-duel and trade rows add the extra term to the plain kill or death value.` + (S.game === 'cs2' ? ' The HLTV CS2 data has no plant or defuse events.' : '');
  watch($('#ledger'));
}

/* ================= 2. money ================= */
function money(d) {
  const r2 = 100 * d.econ_model.r2_oof, lin = 100 * d.econ_model.r2_oof_linear_spend_only, imp = d.impact_model;
  $('#money-text').innerHTML = `For ${GN[S.game]} the model explains <b>${f(r2, 1)}%</b> of the variation in a player's impact from round to round (a straight line on spend alone manages ${f(lin, 1)}%). Knowing only the equipment gap and side predicts the round winner with an AUC of ${f(imp.auc_oof_economy_only, 3)}; knowing what the players did raises it to ${f(imp.lpm_auc_oof, 3)}. So money sets a baseline, but most of what happens in a round is the players.`;
  const sel = $('#bt-role');
  if (sel.dataset.g !== S.game) { sel.innerHTML = ROLES[S.game].map(r => `<option>${r}</option>`).join(''); sel.dataset.g = S.game; }
  sel.onchange = () => buy(d); buy(d);
}
function buy(d) {
  const role = $('#bt-role').value, rows = ['pistol', 'eco', 'force', 'full'].map(b => d.buytype.find(x => x.main_role === role && x.own_buy === b)).filter(Boolean);
  chart('c-buy', { type: 'bar', data: { labels: rows.map(r => r.own_buy[0].toUpperCase() + r.own_buy.slice(1)), datasets: [
      { label: 'Actual', data: rows.map(r => r.mean_rir), backgroundColor: C.green, maxBarThickness: 40 },
      { label: 'Expected for the money', data: rows.map(r => r.mean_expected), backgroundColor: '#555', maxBarThickness: 40 }] },
    options: opts({ scales: { x: ax('', { grid: { display: false }, ticks: { color: C.ink } }), y: ax('Round Impact Rating') },
      plugins: { legend: { display: true, position: 'bottom', labels: { color: C.ink2, boxWidth: 10, boxHeight: 10 } },
        tooltip: { backgroundColor: '#000', callbacks: { label: i => `${i.dataset.label}: ${f(i.raw, 2, true)}` } } } }) });
  $('#bt-table').innerHTML = `<table><thead><tr><th>Buy</th><th class="n">Rounds</th><th class="n">Average spend</th><th class="n">Rounds won</th></tr></thead><tbody>${
    rows.map(r => `<tr><td>${r.own_buy}</td><td class="n">${n0(r.rounds)}</td><td class="n">$${n0(Math.round(r.mean_spend))}</td><td class="n">${f(r.win_pct, 1)}%</td></tr>`).join('')}</tbody></table>`;
}

/* ================= 3. roles ================= */
const MUZZLE = { rifle: 1, rifle_ct: 1, sniper: 1, pistol: 1, flash: 1 };
async function roles() {
  const x = await cross(), cols = x.role_medians.columns, rows = x.role_medians.rows;
  const val = (p, r) => { const row = rows.find(z => z[0] === p); return row ? row[cols.indexOf(r)] : null; };
  const others = (p, r) => cols.filter(c => c !== 'Unnamed: 0' && c !== 'nan' && c !== r && !(r.startsWith('Support') && c.startsWith('Support'))).map(c => val(p, c)).filter(v => v != null);
  const R = [
    ['Entry Fragger', 'rifle', 'AK-47', 2700, 'Takes at least a quarter of the team\'s opening duels; first player into the site on attack.', 'entry_first_engagement_pct', '%', 'of rounds in the first fight'],
    ['AWPer', 'sniper', 'AWP', 4750, 'Has the AWP in hand in at least 40% of rounds.', 'awp_usage_pct', '%', 'of rounds with the AWP'],
    ['Support', 'flash', 'Flashbang', 200, 'Everyone not matched by the other rules, split by a support score built from flashes, utility, trades and assists.', 'sup_flashes_per_round', '', 'flashes per round'],
    ['Lurker', 'pistol', 'Sidearm', 500, 'In the first minute, stands at least 1.25 times the team\'s median distance from teammates.', 'lurk_avg_dist_teammates', ' units', 'from teammates'],
    ['Anchor', 'rifle_ct', 'M4A1-S', 2900, 'On defence, stays within 700 units of one bombsite in half the samples between 15 and 35 seconds.', 'anchor_site_occupancy_pct', '%', 'of mid-round time on the site']];
  const dec = v => v > 50 ? 0 : (v < 5 ? 2 : 1);
  $('#role-table').innerHTML = `<table><thead><tr><th>Role</th><th>Typical weapon</th><th>How I detect it</th><th class="n">Evidence</th></tr></thead><tbody>${
    R.map(([r, w, gun, price, how, p, u, lab]) => { const rc = r === 'Support' ? 'Support (utility)' : r, v = val(p, rc), o = others(p, rc);
      return `<tr><td class="rname">${r}</td><td class="gun">${WEAPONS[w]}<span class="price">${gun}, <b>$${n0(price)}</b></span></td><td class="how">${how}</td>
        <td class="n"><span class="sig">${f(v, dec(v))}${u}</span><span class="vs">${lab}; other roles ${f(Math.min(...o), dec(v))}–${f(Math.max(...o), dec(v))}</span></td></tr>`; }).join('')}
    <tr><td class="rname">IGL</td><td class="gun"><span class="price">any of the above</span></td><td class="how">Flag from a published list of 27 in-game leaders, on top of the role.</td><td class="n"><span class="vs">27 players</span></td></tr></tbody></table>`;
  document.querySelectorAll('#role-table .wpn :is(path, rect, circle)').forEach(p => { try { p.style.setProperty('--len', Math.ceil(p.getTotalLength() + 2)); } catch (e) {} });
  watch($('#role-table'));
}

/* ================= 4. tiers ================= */
const jit = i => { const x = Math.sin(i * 12.9898) * 43758.5453; return (x - Math.floor(x) - .5) * .58; };
const labelTop = { id: 'labelTop', afterDatasetsDraw(ch, _, o) {
  if (!o.points?.length) return; const c = ch.ctx; c.save(); c.font = '600 12px "Archivo Var", sans-serif'; c.fillStyle = C.ink; c.strokeStyle = '#777'; c.lineWidth = 1;
  o.points.forEach(pt => { const x = ch.scales.x.getPixelForValue(pt.x), y = ch.scales.y.getPixelForValue(pt.y);
    c.beginPath(); c.moveTo(x + 5, y - 3); c.lineTo(x + 16, y - 12); c.stroke(); c.fillText(pt.p.n, x + 18, y - 13); });
  c.restore(); } };
function tiers(d) {
  const roles = ROLES[S.game], pts = { Good: [], Average: [], Low: [] }, top = {};
  d.players.forEach(p => { const k = roles.indexOf(p.r); if (k < 0 || !pts[p.tier]) return; const pt = { x: k + jit(p.i + 1), y: p.es, p }; pts[p.tier].push(pt);
    if (!top[p.r] || p.es > top[p.r].y) top[p.r] = pt; });
  const ds = ['Average', 'Low', 'Good'].map(k => ({ type: 'scatter', label: k, data: pts[k], backgroundColor: TIER[k], pointRadius: S.game === 'valorant' ? 2.2 : 3.8, pointHoverRadius: 7, pointBorderWidth: 0 }));
  d.thresholds.forEach(t => { const k = roles.indexOf(t.main_role); if (k < 0) return;
    [[t.p75, C.green], [t.p25, C.red]].forEach(([y, c]) => ds.push({ type: 'scatter', showLine: true, label: 'thr', data: [{ x: k - .42, y }, { x: k + .42, y }], borderColor: c, borderWidth: 1.5, pointRadius: 0, pointHitRadius: 0 })); });
  chart('c-strip', { type: 'scatter', data: { datasets: ds }, plugins: [labelTop], options: opts({ layout: { padding: { top: 26, right: 40 } },
    scales: { x: ax('', { min: -.6, max: roles.length - .4, grid: { display: false }, afterBuildTicks: a => { a.ticks = roles.map((_, i) => ({ value: i })); },
        ticks: { color: C.ink, font: { size: 14 }, callback: v => roles[v] ?? '' } }), y: ax('Win-% points per round above expectation') },
    plugins: { legend: { display: false }, labelTop: { points: S.game === 'valorant' ? [] : Object.values(top) },
      tooltip: { backgroundColor: '#000', filter: i => i.dataset.label !== 'thr', callbacks: { title: it => it[0].raw.p.n,
        label: i => { const p = i.raw.p; return [`${p.r}${p.t ? ', ' + p.t : ''}`, `${p.tier}: ${f(p.es, 2, true)} per round over ${n0(p.rd)} rounds`]; } } } },
    onClick: (e, els) => { const el = els.find(z => S.charts['c-strip'].data.datasets[z.datasetIndex].label !== 'thr'); if (!el) return;
      S.sel = S.charts['c-strip'].data.datasets[el.datasetIndex].data[el.index].p.i; players(d); document.getElementById('players').scrollIntoView(); } }) });
  $('#thr-table').innerHTML = `<table><thead><tr><th>Role</th><th class="n">Players</th><th class="n">Low at or below</th><th class="n">Median</th><th class="n">Good at or above</th></tr></thead><tbody>${
    roles.map(r => d.thresholds.find(t => t.main_role === r)).filter(Boolean).map(t => `<tr><td>${t.main_role}</td><td class="n">${t.players}</td>
      <td class="n r">${f(t.p25, 2, true)}</td><td class="n">${f(t.median, 2, true)}</td><td class="n g">${f(t.p75, 2, true)}</td></tr>`).join('')}</tbody></table>`;
}

/* ================= 5. players ================= */
function players(d) {
  const roles = ROLES[S.game], rs = $('#p-role');
  if (rs.dataset.g !== S.game) {
    rs.innerHTML = '<option value="">Any</option>' + roles.map(r => `<option>${r}</option>`).join(''); rs.dataset.g = S.game;
    $('#p-list').innerHTML = d.players.map(p => `<option value="${esc(p.n)}">`).join(''); $('#p-search').value = '';
    $('#p-search').placeholder = S.game === 'valorant' ? 'Player V-0001' : 's1mple';
  }
  ['#p-role', '#p-tier', '#p-sort'].forEach(s => $(s).onchange = () => list(d));
  $('#p-search').oninput = () => list(d);
  if (S.sel == null || !d.players.find(p => p.i === S.sel)) S.sel = (d.players.find(p => p.n === 's1mple') || d.players[0]).i;
  list(d); card(d, S.sel);
}
function list(d) {
  const q = $('#p-search').value.trim().toLowerCase(), role = $('#p-role').value, tier = $('#p-tier').value, k = $('#p-sort').value;
  const L = d.players.filter(p => (!q || p.n.toLowerCase().includes(q) || (p.t || '').toLowerCase().includes(q)) && (!role || p.r === role) && (!tier || p.tier === tier))
    .sort((a, b) => (b[k] ?? -1e9) - (a[k] ?? -1e9));
  const col = { es: ['Efficiency', p => f(p.es, 2, true)], sa: ['Skill', p => f(p.sa, 1)], ipk: ['Per $1k', p => f(p.ipk, 2, true)], rd: ['Rounds', p => n0(p.rd)] }[k];
  $('#p-table').innerHTML = `<table><thead><tr><th>Player</th><th class="n">${col[0]}</th><th class="n">Tier</th></tr></thead><tbody>${
    L.slice(0, 200).map(p => `<tr class="pick${p.i === S.sel ? ' sel' : ''}" data-i="${p.i}" tabindex="0"><td><b>${esc(p.n)}</b><div class="tm">${esc(p.r)}${p.igl ? ', IGL' : ''}${p.t ? ', ' + esc(p.t) : ''}</div></td>
      <td class="n">${col[1](p)}</td><td class="n"><span class="tier ${p.tier}">${p.tier}</span></td></tr>`).join('')}</tbody></table>
    <div class="more">${L.length ? `${n0(L.length)} player${L.length === 1 ? '' : 's'}${L.length > 200 ? ', first 200 shown' : ''}` : 'No player matches. Clear the search or choose another role or tier.'}</div>`;
  document.querySelectorAll('#p-table tr.pick').forEach(tr => { const go = () => { S.sel = +tr.dataset.i; list(d); card(d, S.sel); }; tr.onclick = go; tr.onkeydown = e => { if (e.key === 'Enter') go(); }; });
  const exact = L.find(p => p.n.toLowerCase() === q); if (q && exact && exact.i !== S.sel) { S.sel = exact.i; list(d); card(d, S.sel); }
}
async function card(d, i) {
  const p = d.players.find(x => x.i === i); if (!p) return;
  const th = d.thresholds.find(t => t.main_role === p.r) || {}, sth = d.skill_thresholds.find(t => t.main_role === p.r) || {};
  const span = th.p75 - th.p25, lo = Math.min(th.p25 - 1.4 * span, p.es - .2), hi = Math.max(th.p75 + 1.4 * span, p.es + .2), at = v => 100 * (v - lo) / (hi - lo);
  const sure = p.sig?.startsWith('above') ? `That is clearly above zero (95% interval ${f(p.lo, 2, true)} to ${f(p.hi, 2, true)}).`
    : p.sig?.startsWith('below') ? `That is clearly below zero (95% interval ${f(p.lo, 2, true)} to ${f(p.hi, 2, true)}).`
    : `With ${n0(p.rd)} rounds the interval (${f(p.lo, 2, true)} to ${f(p.hi, 2, true)}) still includes zero, so it could be noise.`;
  const verdict = `${esc(p.n)} produced ${f(Math.abs(p.es), 2)} win-percentage points per round ${p.es >= 0 ? 'more' : 'less'} than the money predicted, which puts them in the <span class="tier ${p.tier}">${p.tier.toLowerCase()}</span> tier for ${p.r === 'AWPer' ? 'AWPers' : p.r.toLowerCase() + 's'}${p.pct != null ? ` (${ord(p.pct)} percentile)` : ''}. ${sure}`;
  const trend = p.tr && !p.tr.startsWith('Insufficient') ? `Over the last ${p.sw} matches the Skill Index averaged ${f(p.sa, 1)}; the trend is ${p.tr.toLowerCase()} (${f(p.tc, 1, true)} points, q = ${f(p.tq, 2)} after correction)${p.cp ? ', and a change point was flagged before correction only' : ''}.` : `Only ${p.sw || 0} matches in the window, too few for a trend test.`;
  $('#p-card').innerHTML = `<div class="pc-name">${esc(p.n)}</div>
    <div class="pc-sub">${p.t ? esc(p.t) + ', ' : ''}${esc(p.r)}${p.igl ? ' and in-game leader' : ''}. ${n0(p.m)} matches and ${n0(p.rd)} rounds${p.d0 ? `, ${p.d0} to ${p.d1}` : ''}.</div>
    <p class="pc-verdict">${verdict}</p>
    <div class="scale" role="img" aria-label="Economic efficiency against the role thresholds">
      <div class="trk" style="background:linear-gradient(90deg, ${C.red} 0 ${at(th.p25)}%, #333 ${at(th.p25)}% ${at(th.p75)}%, ${C.green} ${at(th.p75)}% 100%)"></div>
      <div class="you" style="left:${at(p.es)}%"></div><div class="lb you-l" style="left:${at(p.es)}%">${f(p.es, 2, true)}</div>
      <div class="lb" style="left:${at(th.p25)}%">low below ${f(th.p25, 2, true)}</div><div class="lb" style="left:${at(th.p75)}%">good above ${f(th.p75, 2, true)}</div></div>
    <div class="stats">
      <div><b>${f(p.rir, 2, true)}</b><span>impact per round (expected ${f(p.exp, 2, true)})</span></div>
      <div><b>$${n0(p.sp)}</b><span>average spend per round</span></div>
      <div><b>${f(p.ipk, 2, true)}</b><span>impact per $1,000 spent</span></div>
      <div><b>${f(p.w, 1)}%</b><span>rounds won</span></div>
      <div><b>${f(p.eef, 2, true)}</b><span>efficiency on full buys</span></div>
      <div><b>${f(p.eeo, 2, true)}</b><span>on force buys</span></div>
      <div><b>${f(p.eee, 2, true)}</b><span>on ecos</span></div>
      <div><b>${f(p.fb, 0)}%</b><span>of rounds on a full buy</span></div></div>
    <p class="pc-trend">${trend}</p>
    <div class="chart md"><canvas id="c-tl" role="img" aria-label="Skill Index per match with 10-match average and weighted form"></canvas></div>`;
  const tl = (await timelines(S.game))[String(p.i)]; if (!tl) return;
  const lab = tl.s.map((_, k) => k + 1), flat = v => lab.map(() => v);
  seen.add('c-tl');
  chart('c-tl', { type: 'line', data: { labels: lab, datasets: [
      { label: 'Match', data: tl.s, showLine: false, pointRadius: 3, pointBackgroundColor: '#777', borderColor: '#777' },
      { label: '10-match average', data: tl.ro, borderColor: C.green, borderWidth: 2, pointRadius: 0, tension: .3, spanGaps: true },
      { label: 'Weighted recent form', data: tl.ew, borderColor: '#e9e9e6', borderWidth: 1.5, pointRadius: 0, tension: .3 },
      { label: `${p.r} good line`, data: flat(sth.skill_good_threshold), borderColor: C.green, borderDash: [4, 4], borderWidth: 1, pointRadius: 0 },
      { label: `${p.r} low line`, data: flat(sth.skill_low_threshold), borderColor: C.red, borderDash: [4, 4], borderWidth: 1, pointRadius: 0 }] },
    options: opts({ interaction: { mode: 'index', intersect: false }, scales: { x: ax('Match', { grid: { display: false } }), y: ax('Skill Index') },
      plugins: { legend: { display: true, position: 'bottom', labels: { color: C.ink2, boxWidth: 12, boxHeight: 1 } }, tooltip: { backgroundColor: '#000', callbacks: {
        title: it => { const k = it[0].dataIndex; return `Match ${k + 1}, ${tl.mp[k] || ''} (${tl.d[k]})`; },
        afterTitle: it => { const k = it[0].dataIndex; return `${tl.k[k]} kills, ${tl.de[k]} deaths, efficiency ${f(tl.ee[k], 2, true)}`; },
        label: i => i.datasetIndex > 2 ? null : `${i.dataset.label}: ${f(i.raw, 1)}` } } } }) });
}

/* ================= 6. form ================= */
function form(d) {
  const c = d.counts, t = c.trend || {}, fl = (t.Improving || 0) + (t.Declining || 0);
  $('#form-text').innerHTML = `In ${GN[S.game]}, ${n0(c.n20)} players had at least 20 matches in their window. Before correcting for the number of tests, ${fl} showed a significant trend and ${c.cp_uncorrected} a change point, which is about the ${f(100 * Math.max(fl, c.cp_uncorrected) / c.n20, 0)}% you would expect by chance when testing that many players at p < 0.05. After a Benjamini–Hochberg correction, <b>${c.cp_fdr} change point${c.cp_fdr === 1 ? '' : 's'}</b> remain.`;
  const v = d.players.filter(p => p.sw >= 20 && p.sa != null).map(p => p.sa), bins = [];
  for (let b = 82.5; b < 120; b += 2.5) bins.push(b);
  chart('c-hist', { type: 'bar', data: { labels: bins.map(b => f(b, 1)), datasets: [{ data: bins.map(b => v.filter(x => x >= b && x < b + 2.5).length),
    backgroundColor: C.green, categoryPercentage: 1, barPercentage: .88 }] },
    options: opts({ scales: { x: ax('Average Skill Index over the window', { grid: { display: false } }), y: ax('Players') },
      plugins: { legend: { display: false }, tooltip: { backgroundColor: '#000', callbacks: { title: it => `${it[0].label} to ${f(+it[0].label + 2.5, 1)}`, label: i => `${i.raw} players` } } } }) });
}

/* ================= 7. three games ================= */
async function games() {
  const x = await cross(), G = ['csgo', 'cs2', 'valorant'], by = Object.fromEntries(x.comparison.map(r => [r.game, r]));
  const rows = [['Player-rounds', r => n0(r.player_rounds)], ['Players', r => n0(r.players)], ['Players with a full 50-match window', r => n0(r.players_full_50)],
    ['Round-winner AUC, from actions', r => f(r.impact_auc_oof, 3)], ['Round-winner AUC, from economy only', r => f(r.economy_only_auc, 3)], ['Round impact explained by money', r => f(100 * r.expected_impact_r2, 1) + '%'],
    ['Value of a kill / a death', r => `${f(r.w_kill, 1, true)} / ${f(r.w_death, 1, true)}`], ['Value of a plant / a defuse', r => Math.abs(r.w_plant) < .01 ? 'not in data' : `${f(r.w_plant, 1, true)} / ${f(r.w_defuse, 1, true)}`],
    ['Good line, range across roles', r => r.good_threshold_range], ['Change points after correction', r => n0(r.change_points_fdr)]];
  $('#cg-table').innerHTML = `<table><thead><tr><th></th>${G.map(g => `<th class="n">${GN[g]}</th>`).join('')}</tr></thead><tbody>${rows.map(([l, fn]) => `<tr><td>${l}</td>${G.map(g => `<td class="n">${fn(by[g])}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
  const own = Object.fromEntries(G.map(g => [g, x.transfer.find(t => t.train === g)[g]]));
  $('#tr-table').innerHTML = `<table><thead><tr><th>Trained on</th>${G.map(g => `<th class="n">${GN[g]}</th>`).join('')}</tr></thead><tbody>${
    ['csgo', 'cs2', 'valorant', 'pooled'].map(tr => x.transfer.find(t => t.train === tr)).map(r => `<tr><td>${GN[r.train] || 'All three'}</td>${G.map(g =>
      `<td class="n${r.train === g ? ' g' : ''}" title="${f(100 * r[g] / own[g], 0)}% of ${GN[g]}'s own model">${f(r[g], 4)}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
  const pts = { Good: [], Average: [], Low: [] }; x.wpa.players.forEach(p => pts[p[4]]?.push({ x: p[2], y: p[3], p }));
  chart('c-wpa', { type: 'scatter', data: { datasets: ['Average', 'Low', 'Good'].map(k => ({ label: k, data: pts[k], backgroundColor: TIER[k], pointRadius: 3.8, pointHoverRadius: 7, pointBorderWidth: 0 })) },
    options: opts({ scales: { x: ax('From round outcomes (my rating)'), y: ax('From event-level win probability') },
      plugins: { legend: { display: false }, tooltip: { backgroundColor: '#000', callbacks: { title: it => it[0].raw.p[0], label: i => { const p = i.raw.p; return [p[1], `round outcomes ${f(p[2], 2, true)}, event level ${f(p[3], 2, true)}`]; } } } } }) });
  const s = x.wpa.summary;
  $('#wpa-cap').textContent = `Each dot is one of 267 CS2 players with full demo data: economic efficiency from my rating (x) against the same quantity from event-level win probability added (y), coloured by the event-level tier. Correlation ${f(s.player_level_pearson_ee, 2)}; ${f(s.tier_agreement_pct, 0)}% get the same tier and ${f(s.opposite_tiers_pct, 1)}% land in opposite tiers.`;
}

/* ================= the page is a round: clock + key numbers ================= */
const SEC_NAMES = { price: 'Action values', money: 'Money', roles: 'Roles', tiers: 'Tiers', players: 'Player lookup', form: 'Form', games: 'Three games', notes: 'Notes' };
function setKey(id, val, label) {
  const k = document.getElementById(id); if (!k) return;
  if (k.textContent !== val) { k.textContent = val; k.classList.remove('swap'); void k.offsetWidth; k.classList.add('swap'); }
  if (label != null) document.getElementById(id + '-l').innerHTML = label;
}
function keys(d) {
  const w = d.impact_model.weights_win_prob_points_per_unit;
  setKey('k-price', f(w.kills, 1, true), 'points of win probability for a single kill');
  setKey('k-money', f(100 * d.econ_model.r2_oof, 1) + '%', 'of a player\'s round impact is explained by money');
  const best = d.players.reduce((a, b) => (b.es > a.es ? b : a));
  setKey('k-tiers', f(best.es, 2, true), `<span>${esc(best.n)}</span>, the highest economic efficiency in ${GN[S.game]}`);
  setKey('k-players', n0(d.players.length), `${GN[S.game]} players with 100+ rounds you can look up`);
  setKey('k-form', String(d.counts.cp_fdr), `change points survive correction, out of ${n0(d.counts.n20)} ${GN[S.game]} players tested`);
}
function roundClock() {
  const clock = $('#hud-clock'), sec = $('#hud-sec'), bar = $('#progress'), keysEl = [...document.querySelectorAll('.key')];
  let ticking = false;
  const update = () => {
    ticking = false;
    const vh = innerHeight, max = document.documentElement.scrollHeight - vh, frac = max > 0 ? Math.min(1, scrollY / max) : 0;
    const late = frac > .86, left = late ? 40 * (1 - frac) / .14 : 115 * (1 - frac / .86);
    clock.textContent = `${Math.floor(left / 60)}:${String(Math.floor(left % 60)).padStart(2, '0')}`;
    clock.classList.toggle('late', late); bar.classList.toggle('late', late); bar.style.width = (100 * frac).toFixed(2) + '%';
    let cur = 'Intro';
    keysEl.forEach(k => { const s = k.parentElement, r = s.getBoundingClientRect();
      if (r.top < vh * .45) cur = SEC_NAMES[s.id] || cur;
      const p = reduced ? 1 : Math.max(0, Math.min(1, (vh * .8 - r.top) / Math.max(vh * .9, r.height * .7)));
      k.querySelector('.kn').style.setProperty('--p', (100 * p).toFixed(1) + '%'); k.classList.toggle('done', p >= .999); });
    sec.textContent = late ? `${cur}, bomb planted` : cur;
  };
  addEventListener('scroll', () => { if (!ticking) { ticking = true; requestAnimationFrame(update); } }, { passive: true });
  addEventListener('resize', update); update();
}

/* ================= wiring ================= */
async function renderGame() {
  document.querySelectorAll('.gname').forEach(e => e.textContent = GN[S.game]);
  const d = await game(S.game); ledger(d); money(d); tiers(d); players(d); form(d); keys(d);
}
document.querySelectorAll('.game button').forEach(b => b.addEventListener('click', () => {
  document.querySelectorAll('.game button').forEach(x => x.setAttribute('aria-checked', String(x === b)));
  S.game = b.dataset.game; S.sel = null; renderGame();
}));
window.addEventListener('DOMContentLoaded', async () => {
  Chart.defaults.font.family = '"Archivo Var", "Archivo", system-ui, sans-serif'; Chart.defaults.font.size = 12.5; Chart.defaults.color = C.ink2;
  crosshair(); replay(); await renderGame(); await roles(); await games(); roundClock();
});
