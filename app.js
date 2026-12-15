/* Round economics: site logic. Data in ./data is built from the repo CSVs by cross_game/build_site_data.py */
const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const C = { ct: css('--ct'), t: css('--t'), cash: css('--cash'), hit: css('--hit'), avg: css('--avg'), paper: css('--paper'), dust: css('--dust'),
  seam: css('--seam'), gun2: css('--gun-2'), r: [css('--r1'), css('--r2'), css('--r3'), css('--r4'), css('--r5')] };
const TIER = { Good: C.cash, Average: C.avg, Low: C.hit };
const ROLES = { csgo: ['Entry Fragger', 'AWPer', 'Support', 'Lurker', 'Anchor'], cs2: ['Entry Fragger', 'AWPer', 'Support', 'Lurker', 'Anchor'],
  valorant: ['Duelist', 'Initiator', 'Controller', 'Sentinel'] };
const ROLE_COL = { 'Entry Fragger': C.r[0], AWPer: C.r[1], Support: C.r[2], Lurker: C.r[3], Anchor: C.r[4], Duelist: C.r[0], Initiator: C.r[1], Controller: C.r[2], Sentinel: C.r[3] };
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

const seen = new Set(), pending = {};
const chartIO = new IntersectionObserver(es => es.forEach(e => { if (!e.isIntersecting) return; const id = e.target.id; seen.add(id); chartIO.unobserve(e.target);
  if (pending[id]) { S.charts[id]?.destroy(); S.charts[id] = new Chart(e.target, pending[id]); delete pending[id]; } }), { threshold: .25 });
function chart(id, cfg) {
  const el = document.getElementById(id); if (!el) return;
  if (seen.has(id) || reduced) { seen.add(id); S.charts[id]?.destroy(); S.charts[id] = new Chart(el, cfg); return; }
  pending[id] = cfg; chartIO.observe(el);
}
const opts = (extra = {}) => Object.assign({ responsive: true, maintainAspectRatio: false, animation: { duration: reduced ? 0 : 1100, easing: 'easeOutQuart' },
  transitions: { resize: { animation: { duration: 0 } } },
  plugins: { legend: { display: false }, tooltip: { backgroundColor: '#050505', borderColor: C.seam, borderWidth: 1, padding: 10, titleFont: { weight: '700' } } } }, extra);
const ax = (title, extra = {}) => Object.assign({ grid: { color: '#1c1c1c', drawTicks: false }, border: { display: false },
  ticks: { color: C.dust, padding: 6 }, title: { display: !!title, text: title, color: C.dust } }, extra);

/* ================= counters ================= */
function countUp(el) {
  if (el.dataset.done) return; el.dataset.done = 1;
  const to = +el.dataset.count, dec = +(el.dataset.dec || 0), pre = el.dataset.pre || '', suf = el.dataset.suf || '';
  const fmt = v => pre + (dec ? v.toFixed(dec) : Math.round(v).toLocaleString('en-US')) + suf;
  if (reduced) { el.textContent = fmt(to); return; }
  const t0 = performance.now(), dur = 1300;
  const tick = now => { const k = Math.min(1, (now - t0) / dur), e = 1 - Math.pow(1 - k, 4); el.textContent = fmt(to * e); if (k < 1) requestAnimationFrame(tick); };
  requestAnimationFrame(tick);
}
const revealIO = new IntersectionObserver(es => es.forEach(e => { if (!e.isIntersecting) return; const el = e.target; el.classList.add('in'); revealIO.unobserve(el);
  el.querySelectorAll?.('[data-count]').forEach(countUp); if (el.dataset?.count) countUp(el); }), { threshold: .18, rootMargin: '0px 0px -8% 0px' });
function watch(root = document) {
  root.querySelectorAll('.sec-head, .ledger, .role, .panel, .tbl, .counts, .explain, .pipeline li, .hero-facts, .tools, .explorer').forEach(el => {
    if (el.dataset.watched) return; el.dataset.watched = 1;
    if (!el.matches('.sec-head, .ledger, .role')) el.classList.add('rv');
    if (reduced) { el.classList.add('in'); el.querySelectorAll('[data-count]').forEach(countUp); } else revealIO.observe(el);
  });
}

/* ================= hero: crosshair, money tick, tracers ================= */
function heroFx() {
  const hero = $('#hero'), xh = $('#xhair');
  if (!reduced && matchMedia('(hover: hover) and (pointer: fine)').matches) {
    hero.addEventListener('mousemove', e => { const r = hero.getBoundingClientRect(); xh.style.transform = `translate(${e.clientX - r.left}px, ${e.clientY - r.top}px)`; hero.classList.add('aim'); });
    hero.addEventListener('mouseleave', () => hero.classList.remove('aim'));
    hero.addEventListener('mousedown', e => {
      const r = hero.getBoundingClientRect(), m = document.createElement('span'); m.className = 'hitmark';
      m.style.left = (e.clientX - r.left) + 'px'; m.style.top = (e.clientY - r.top) + 'px'; hero.appendChild(m); setTimeout(() => m.remove(), 400);
      xh.classList.add('fire'); setTimeout(() => xh.classList.remove('fire'), 110);
    });
  }
  document.querySelectorAll('[data-money]').forEach((el, k) => {
    const to = +el.dataset.money; if (reduced) return;
    const t0 = performance.now() + k * 250, dur = 1100;
    const tick = now => { const q = Math.max(0, Math.min(1, (now - t0) / dur)), e = 1 - Math.pow(1 - q, 3);
      el.textContent = '$' + Math.round(to * e).toLocaleString('en-US'); if (q < 1) requestAnimationFrame(tick); };
    el.textContent = '$0'; requestAnimationFrame(tick);
  });
}
function tracer(side) {
  if (reduced) return; const box = $('#tracers'), n = 1 + Math.floor(Math.random() * 2);
  for (let k = 0; k < n; k++) { const t = document.createElement('i'); t.className = 'tracer ' + (side === 'T' ? 't' : 'ct');
    t.style.top = (12 + Math.random() * 76) + '%'; t.style.animationDelay = (k * 70) + 'ms'; box.appendChild(t); setTimeout(() => t.remove(), 900); }
}

/* ================= hero replay ================= */
const NAMES = { T: 'OG', CT: 'ALGO' };
async function replay() {
  const R = await get('data/round.json'), ev = R.events;
  const feed = $('#feed'), ctBar = $('#wp-ct'), clock = $('#r-clock');
  const pips = (el, alive, total = 5) => { el.innerHTML = Array.from({ length: total }, (_, i) => `<i class="${i < alive ? '' : 'dead'}"></i>`).join(''); };
  const setWP = p => { ctBar.style.width = (100 * p).toFixed(1) + '%';
    $('#wp-ct-lab').textContent = `ALGO ${f(100 * p, 1)}%`; $('#wp-t-lab').textContent = `OG ${f(100 - 100 * p, 1)}%`; };
  const clockAt = (t, plantT) => { if (plantT != null && t >= plantT) { const left = Math.max(0, 40 - (t - plantT)); clock.classList.add('bomb'); return `0:${String(Math.floor(left)).padStart(2, '0')}`; }
    clock.classList.remove('bomb'); const left = Math.max(0, 115 - t); return `${Math.floor(left / 60)}:${String(Math.floor(left % 60)).padStart(2, '0')}`; };
  const after = i => ev[i + 1] ? [ev[i + 1].ta, ev[i + 1].ca] : [ev[i].ta, ev[i].ca];
  const line = (e, i) => {
    const side = e.as === 'T' ? 'tt' : 'cc', vside = e.as === 'T' ? 'cc' : 'tt';
    const d = 100 * (e.p - e.pb), cls = d >= 0 ? 'up' : 'down';
    const txt = e.k === 'kill' ? `<span class="${side}">${esc(e.a)}</span><span class="act">killed</span><span class="${vside}">${esc(e.v)}</span>`
      : e.k === 'plant' ? `<span class="${side}">${esc(e.a)}</span><span class="act">planted the bomb</span>`
      : `<span class="${side}">${esc(e.a)}</span><span class="act">defused the bomb</span>`;
    const m = Math.floor(e.t / 60), s = Math.floor(e.t % 60);
    return `<li class="${Math.abs(d) >= 10 ? 'big' : ''}"><span class="ts">${m}:${String(s).padStart(2, '0')}</span><span class="who">${txt}</span><span class="d ${cls}" title="Change in ALGO's chance to win">ALGO ${f(d, 1, true)}</span></li>`;
  };
  const plantT = ev.find(e => e.k === 'plant')?.t;
  let timer = null;
  const run = () => {
    clearTimeout(timer); feed.innerHTML = ''; $('.replay').classList.remove('won'); pips($('#pips-t'), 5); pips($('#pips-ct'), 5); setWP(ev[0].p); clock.textContent = '1:55';
    if (reduced) { ev.slice(1).forEach((e, i) => feed.insertAdjacentHTML('beforeend', line(e, i + 1)));
      const [ta, ca] = after(ev.length - 1); pips($('#pips-t'), ta); pips($('#pips-ct'), ca); setWP(ev.at(-1).p); clock.textContent = clockAt(ev.at(-1).t, plantT); return; }
    let i = 1;
    const step = () => {
      const e = ev[i]; feed.insertAdjacentHTML('beforeend', line(e, i));
      if (e.k === 'kill') tracer(e.as);
      if (Math.abs(e.p - e.pb) >= 0.10) { const rp = $('.replay'), bar = $('.wp-bar');
        rp.classList.remove('shake'); bar.classList.remove('hit'); void rp.offsetWidth; rp.classList.add('shake'); bar.classList.add('hit'); }
      if (i === ev.length - 1) setTimeout(() => $('.replay').classList.add('won'), 600);
      const [ta, ca] = after(i); pips($('#pips-t'), ta); pips($('#pips-ct'), ca); setWP(e.p); clock.textContent = clockAt(e.t, plantT);
      i++; if (i < ev.length) timer = setTimeout(step, Math.min(1900, Math.max(750, (ev[i].t - e.t) * 70)));
    };
    timer = setTimeout(step, 900);
  };
  $('#replay-btn').onclick = run;
  run();
}

/* ================= action ledger ================= */
function ledger(d) {
  const w = d.impact_model.weights_win_prob_points_per_unit, g = k => w[k] || 0;
  const rows = [['Defuse the bomb', g('defused_spike')], ['Win the opening duel', g('kills') + g('first_kill')], ['Plant the bomb', g('planted_spike')],
    ['Kill', g('kills')], ['Kill that trades a teammate', g('kills') + g('trades')], ['Assist', g('assists')], ['Utility assist', g('util_assists')],
    ['Lose the opening duel', g('deaths') + g('first_death')], ['Die', g('deaths')]].filter(r => Math.abs(r[1]) >= 0.05).sort((a, b) => b[1] - a[1]);
  const M = 30;
  $('#ledger').innerHTML = `<div class="hd">Action</div><div class="hd" style="text-align:right;padding-right:8px">Costs the team</div><div class="hd" style="padding-left:8px">Helps the team</div><div class="hd" style="text-align:right">Win-% pts</div>` +
    rows.map(([k, v], i) => `<div class="row" style="--i:${i}"><div class="nm">${k}</div><div class="neg"><div class="bar-n" style="width:${v < 0 ? 100 * -v / M : 0}%"></div></div><div class="pos"><div class="bar-p" style="width:${v > 0 ? 100 * v / M : 0}%"></div></div><div class="val ${v >= 0 ? 'p' : 'n'}">${f(v, 1, true)}</div></div>`).join('');
  $('#ledger-foot').textContent = `${GN[S.game]}: learned from ${n0(d.impact_model.team_rounds)} team-rounds; the model picks the round winner with out-of-fold AUC ${f(d.impact_model.lpm_auc_oof, 3)}. Opening-duel and trade rows combine the kill or death value with its extra term.` +
    (S.game === 'cs2' ? ' The HLTV CS2 table has no plant or defuse events, so those rows are missing.' : '');
}

/* ================= money ================= */
function money(d) {
  const r2 = 100 * d.econ_model.r2_oof, imp = d.impact_model;
  $('#explain').innerHTML = `<div class="big-line" data-count="${r2.toFixed(1)}" data-dec="1" data-suf="%">${f(r2, 1)}%</div>
    <p>of the round-to-round variation in a ${GN[S.game]} player's impact is explained by money and context. The remaining ${f(100 - r2, 0)}% is the player, the opponents and luck.</p>
    <div class="share" aria-hidden="true"><div class="a" style="width:${r2}%"></div><div class="b"></div></div>
    <div class="share-lab"><span>Money and context</span><span>Everything else</span></div>
    <p style="margin-top:22px">Knowing only the equipment gap and side predicts who wins a round with AUC <b>${f(imp.auc_oof_economy_only, 3)}</b>. Knowing what the players did raises it to <b>${f(imp.lpm_auc_oof, 3)}</b>.</p>`;
  const sel = $('#bt-role');
  if (sel.dataset.g !== S.game) { sel.innerHTML = ROLES[S.game].map(r => `<option>${r}</option>`).join(''); sel.dataset.g = S.game; }
  sel.onchange = () => buy(d); buy(d);
  const ex = $('#explain'); if (ex.classList.contains('in')) { const b = ex.querySelector('[data-count]'); b && countUp(b); }
}
function buy(d) {
  const role = $('#bt-role').value, order = ['pistol', 'eco', 'force', 'full'];
  const rows = order.map(b => d.buytype.find(x => x.main_role === role && x.own_buy === b)).filter(Boolean);
  chart('c-buy', { type: 'bar', data: { labels: rows.map(r => r.own_buy[0].toUpperCase() + r.own_buy.slice(1)), datasets: [
      { label: 'Actual impact', data: rows.map(r => r.mean_rir), backgroundColor: C.ct, borderRadius: 3, maxBarThickness: 44 },
      { label: 'Expected for that money', data: rows.map(r => r.mean_expected), backgroundColor: '#5a5a5a', borderRadius: 3, maxBarThickness: 44 }] },
    options: opts({ scales: { x: ax('', { grid: { display: false }, ticks: { color: C.paper } }), y: ax('Round Impact Rating') },
      plugins: { legend: { display: true, position: 'bottom', labels: { color: C.dust, boxWidth: 12, boxHeight: 12 } },
        tooltip: { callbacks: { label: i => `${i.dataset.label}: ${f(i.raw, 2, true)}` } } } }) });
  $('#bt-table').innerHTML = `<table><thead><tr><th>Buy</th><th class="n">Rounds</th><th class="n">Average spend</th><th class="n">Rounds won</th></tr></thead><tbody>${
    rows.map(r => `<tr><td>${r.own_buy}</td><td class="n">${n0(r.rounds)}</td><td class="n">$${n0(Math.round(r.mean_spend))}</td><td class="n">${f(r.win_pct, 1)}%</td></tr>`).join('')}</tbody></table>`;
}

/* ================= roles ================= */
const MUZZLE = { rifle: [95, 42], rifle_ct: [94, 42], sniper: [96, 48], pistol: [80, 41], flash: [50, 45] };
async function roles() {
  const x = await cross(), cols = x.role_medians.columns, rows = x.role_medians.rows;
  const val = (p, r) => { const row = rows.find(z => z[0] === p); return row ? row[cols.indexOf(r)] : null; };
  const others = (p, r) => cols.filter(c => c !== 'Unnamed: 0' && c !== 'nan' && c !== r && !(r.startsWith('Support') && c.startsWith('Support'))).map(c => val(p, c)).filter(v => v != null);
  const rng = a => `${f(Math.min(...a), a[0] > 50 ? 0 : 1)}–${f(Math.max(...a), a[0] > 50 ? 0 : 1)}`;
  const cards = [
    ['Entry Fragger', 'rifle', 'AK-47', 2700, 'First through the door on attack. Takes the opening duel so the rest of the team can trade and take space.', 'entry_first_engagement_pct', '%', 'of rounds in the first fight', 'Takes at least a quarter of the team\'s opening duels.'],
    ['AWPer', 'sniper', 'AWP', 4750, 'Carries the most expensive gun in the game. Holds long angles and turns one shot into one kill.', 'awp_usage_pct', '%', 'of rounds with the AWP', 'AWP in hand in at least 40% of rounds.'],
    ['Support', 'flash', 'Flashbang', 200, 'Spends on utility instead of frags. Blinds defenders for the entry and trades kills.', 'sup_flashes_per_round', '', 'flashes per round', 'Everyone who is not one of the others, split by a support score.'],
    ['Lurker', 'pistol', 'Sidearm', 500, 'Plays alone on the far side of the map, catching rotations from behind and reporting what the defence does.', 'lurk_avg_dist_teammates', ' u', 'from the nearest teammates', 'At least 1.25 times the team\'s median distance to teammates in the first minute.'],
    ['Anchor', 'rifle_ct', 'M4A1-S', 2900, 'Holds one bombsite on defence, often alone, and delays the attack until help rotates in.', 'anchor_site_occupancy_pct', '%', 'of mid-round time on the site', 'Within 700 units of a site in half the samples between 15 and 35 seconds.']];
  const sigRole = { 'Support': 'Support (utility)' };
  $('#role-cards').innerHTML = cards.map(([r, w, gun, price, desc, p, u, lab, rule]) => {
    const rc = sigRole[r] || r, v = val(p, rc), o = others(p, rc);
    const dec = v > 50 ? 0 : (v < 5 ? 2 : 1);
    const mz = MUZZLE[w];
    return `<article class="role${w === 'flash' ? ' nade' : ''}"><span class="swatch" style="background:${ROLE_COL[r]}"></span><h3>${r}</h3><div class="gun" style="--muzzle:${mz[0]}%;--muzzle-y:${mz[1]}%">${WEAPONS[w]}</div>
      <div class="price"><span>${gun}</span><b>$${n0(price)}</b></div><p>${desc}</p>
      <div class="sig"><strong>${f(v, dec)}${u}</strong><span>${lab}<br>other roles ${rng(o)}${u}</span></div>
      <div class="rule-t">${rule}</div></article>`;
  }).join('');
  document.querySelectorAll('.role .wpn :is(path, rect, circle)').forEach(p => { try { p.style.setProperty('--len', Math.ceil(p.getTotalLength() + 2)); } catch (e) {} });
  watch($('#role-cards'));
}

/* ================= tiers ================= */
const jit = i => { const x = Math.sin(i * 12.9898) * 43758.5453; return (x - Math.floor(x) - .5) * .58; };
function tiers(d) {
  const roles = ROLES[S.game], pts = { Good: [], Average: [], Low: [] };
  d.players.forEach(p => { const k = roles.indexOf(p.r); if (k >= 0 && pts[p.tier]) pts[p.tier].push({ x: k + jit(p.i + 1), y: p.es, p }); });
  const ds = ['Average', 'Low', 'Good'].map(k => ({ type: 'scatter', label: k, data: pts[k], backgroundColor: TIER[k], pointRadius: S.game === 'valorant' ? 2.4 : 4.2,
    pointHoverRadius: 8, pointBorderColor: C.gun2, pointBorderWidth: 1 }));
  d.thresholds.forEach(t => { const k = roles.indexOf(t.main_role); if (k < 0) return;
    [[t.p75, C.cash], [t.p25, C.hit]].forEach(([y, c]) => ds.push({ type: 'scatter', showLine: true, label: 'thr', data: [{ x: k - .42, y }, { x: k + .42, y }], borderColor: c, borderWidth: 2.5, pointRadius: 0, pointHitRadius: 0 })); });
  chart('c-strip', { type: 'scatter', data: { datasets: ds }, options: opts({
    scales: { x: ax('', { min: -.6, max: roles.length - .4, grid: { display: false }, afterBuildTicks: a => { a.ticks = roles.map((_, i) => ({ value: i })); },
        ticks: { color: C.paper, font: { size: 14, weight: '600' }, callback: v => roles[v] ?? '' } }),
      y: ax('Economic efficiency, win-% points per round') },
    plugins: { legend: { display: false }, tooltip: { filter: i => i.dataset.label !== 'thr', callbacks: {
      title: it => it[0].raw.p.n, label: i => { const p = i.raw.p; return [`${p.r}${p.t ? ', ' + p.t : ''}`, `${p.tier}: ${f(p.es, 2, true)} per round`, `${n0(p.rd)} rounds`]; } } } },
    onClick: (e, els) => { const el = els.find(z => S.charts['c-strip'].data.datasets[z.datasetIndex].label !== 'thr'); if (!el) return;
      S.sel = S.charts['c-strip'].data.datasets[el.datasetIndex].data[el.index].p.i; players(d); document.getElementById('players').scrollIntoView(); } }) });
  $('#thr-table').innerHTML = `<table><thead><tr><th>Role</th><th class="n">Players</th><th class="n">Low at or below</th><th class="n">Median</th><th class="n">Good at or above</th></tr></thead><tbody>${
    roles.map(r => d.thresholds.find(t => t.main_role === r)).filter(Boolean).map(t => `<tr><td><span style="color:${ROLE_COL[t.main_role]}">●</span> ${t.main_role}</td><td class="n">${t.players}</td>
      <td class="n" style="color:${C.hit}">${f(t.p25, 2, true)}</td><td class="n">${f(t.median, 2, true)}</td><td class="n" style="color:${C.cash}">${f(t.p75, 2, true)}</td></tr>`).join('')}</tbody></table>`;
}

/* ================= players ================= */
function players(d) {
  const roles = ROLES[S.game], rs = $('#p-role');
  if (rs.dataset.g !== S.game) {
    rs.innerHTML = '<option value="">Any</option>' + roles.map(r => `<option>${r}</option>`).join(''); rs.dataset.g = S.game;
    $('#p-list').innerHTML = d.players.map(p => `<option value="${esc(p.n)}">`).join(''); $('#p-search').value = '';
    $('#p-search').placeholder = S.game === 'valorant' ? 'Player V-0001…' : 's1mple, ZywOo, NAVI…';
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
  $('#p-table').innerHTML = `<table><thead><tr><th>Player</th><th>Role</th><th class="n">${col[0]}</th><th>Tier</th></tr></thead><tbody>${
    L.slice(0, 200).map(p => `<tr class="pick${p.i === S.sel ? ' sel' : ''}" data-i="${p.i}" tabindex="0"><td><b>${esc(p.n)}</b>${p.t ? `<div class="tm">${esc(p.t)}</div>` : ''}</td>
      <td><span style="color:${ROLE_COL[p.r]}">●</span> ${esc(p.r)}${p.igl ? ', IGL' : ''}</td><td class="n">${col[1](p)}</td><td><span class="tier ${p.tier}">${p.tier}</span></td></tr>`).join('')}</tbody></table>
    <div class="more">${L.length ? `${n0(L.length)} player${L.length === 1 ? '' : 's'}${L.length > 200 ? ', first 200 shown' : ''}` : 'No player matches. Clear the search or pick another role or tier.'}</div>`;
  document.querySelectorAll('#p-table tr.pick').forEach(tr => { const go = () => { S.sel = +tr.dataset.i; list(d); card(d, S.sel); };
    tr.onclick = go; tr.onkeydown = e => { if (e.key === 'Enter') go(); }; });
  const exact = L.find(p => p.n.toLowerCase() === q); if (q && exact && exact.i !== S.sel) { S.sel = exact.i; list(d); card(d, S.sel); }
}
async function card(d, i) {
  const p = d.players.find(x => x.i === i); if (!p) return;
  const th = d.thresholds.find(t => t.main_role === p.r) || {}, sth = d.skill_thresholds.find(t => t.main_role === p.r) || {};
  const span = th.p75 - th.p25, lo = Math.min(th.p25 - 1.4 * span, p.es - .2), hi = Math.max(th.p75 + 1.4 * span, p.es + .2), at = v => 100 * (v - lo) / (hi - lo);
  const trend = p.tr && !p.tr.startsWith('Insufficient') ? `${p.tr} over the window (${f(p.tc, 1, true)} points, p = ${f(p.tp, 3)}; after correcting for multiple players, q = ${f(p.tq, 2)}).` : 'Too few matches for a trend test.';
  $('#p-card').innerHTML = `
    <div class="pc-top"><div><div class="pc-name">${esc(p.n)}</div>
      <div class="pc-sub">${p.t ? esc(p.t) + ', ' : ''}<span style="color:${ROLE_COL[p.r]}">${esc(p.r)}</span>${p.igl ? ' and in-game leader' : ''}. ${n0(p.m)} matches, ${n0(p.rd)} rounds${p.d0 ? `, ${p.d0} to ${p.d1}` : ''}.</div></div>
      <div class="verdict"><span class="tier ${p.tier}">${p.tier}</span><small>economic performer${p.pct != null ? `, ${p.pct}th percentile among ${p.r}s` : ''}</small></div></div>
    <div class="scale" role="img" aria-label="Economic efficiency ${f(p.es, 2, true)} against the ${p.r} thresholds">
      <div class="trk" style="background:linear-gradient(90deg, ${C.hit} 0 ${at(th.p25)}%, #3a3a3a ${at(th.p25)}% ${at(th.p75)}%, ${C.cash} ${at(th.p75)}% 100%)"></div>
      <div class="you" style="left:${at(p.es)}%"></div><div class="lb you-l" style="left:${at(p.es)}%">${f(p.es, 2, true)}</div>
      <div class="lb" style="left:${at(th.p25)}%">Low line ${f(th.p25, 2, true)}</div><div class="lb" style="left:${at(th.p75)}%">Good line ${f(th.p75, 2, true)}</div></div>
    <div class="stats">
      <div><b>${f(p.rir, 2, true)}</b><span>impact per round, against ${f(p.exp, 2, true)} expected</span></div>
      <div><b>${f(p.lo, 2, true)} to ${f(p.hi, 2, true)}</b><span>95% interval: ${esc(p.sig)}</span></div>
      <div><b>$${n0(p.sp)}</b><span>average spend per round</span></div>
      <div><b>${f(p.ipk, 2, true)}</b><span>impact per $1,000 spent</span></div>
      <div><b>${f(p.eef, 2, true)}</b><span>efficiency on full buys</span></div>
      <div><b>${f(p.eeo, 2, true)}</b><span>efficiency on force buys</span></div>
      <div><b>${f(p.eee, 2, true)}</b><span>efficiency on ecos</span></div>
      <div><b>${f(p.w, 1)}%</b><span>rounds won</span></div></div>
    <h3>Last ${p.sw || 0} match${p.sw === 1 ? '' : 'es'}: skill ${f(p.sa, 1)} (${f(p.sl, 1)} to ${f(p.sh, 1)})</h3>
    <p class="pc-trend">${trend} ${p.cp ? 'A change point was flagged before correction.' : 'No change point.'}</p>
    <div class="chart md"><canvas id="c-tl" role="img" aria-label="Skill Index per match with 10-match rolling average and weighted form"></canvas></div>`;
  const tl = (await timelines(S.game))[String(p.i)]; if (!tl) return;
  const lab = tl.s.map((_, k) => k + 1), flat = v => lab.map(() => v);
  chart('c-tl', { type: 'line', data: { labels: lab, datasets: [
      { label: 'Match', data: tl.s, showLine: false, pointRadius: 3.5, pointBackgroundColor: '#6e6e6e', pointBorderColor: C.gun2, borderColor: '#6e6e6e' },
      { label: '10-match average', data: tl.ro, borderColor: C.ct, borderWidth: 2.2, pointRadius: 0, tension: .3, spanGaps: true },
      { label: 'Weighted form', data: tl.ew, borderColor: '#f2f2f2', borderWidth: 2, pointRadius: 0, tension: .3 },
      { label: `${p.r} good line`, data: flat(sth.skill_good_threshold), borderColor: C.cash, borderDash: [5, 4], borderWidth: 1.4, pointRadius: 0 },
      { label: `${p.r} low line`, data: flat(sth.skill_low_threshold), borderColor: C.hit, borderDash: [5, 4], borderWidth: 1.4, pointRadius: 0 }] },
    options: opts({ interaction: { mode: 'index', intersect: false }, scales: { x: ax('Match', { grid: { display: false } }), y: ax('Skill Index') },
      plugins: { legend: { display: true, position: 'bottom', labels: { color: C.dust, boxWidth: 12, boxHeight: 2 } }, tooltip: { callbacks: {
        title: it => { const k = it[0].dataIndex; return `Match ${k + 1}, ${tl.mp[k] || ''} (${tl.d[k]})`; },
        afterTitle: it => { const k = it[0].dataIndex; return `${tl.k[k]} kills, ${tl.de[k]} deaths, efficiency ${f(tl.ee[k], 2, true)}`; },
        label: i => i.datasetIndex > 2 ? null : `${i.dataset.label}: ${f(i.raw, 1)}` } } } }) });
}

/* ================= form ================= */
function form(d) {
  const c = d.counts, t = c.trend || {}, box = $('#form-counts');
  $('#form-counts').innerHTML = `<div><strong data-count="${c.n20}">${n0(c.n20)}</strong><span>${GN[S.game]} players with 20+ matches in their window</span></div>
    <div><strong data-count="${(t.Improving || 0) + (t.Declining || 0)}">${n0((t.Improving || 0) + (t.Declining || 0))}</strong><span>trends flagged before correction</span></div>
    <div><strong data-count="${c.cp_uncorrected}">${n0(c.cp_uncorrected)}</strong><span>change points flagged before correction</span></div>
    <div class="zero"><strong data-count="${c.cp_fdr}">${n0(c.cp_fdr)}</strong><span>change points that survive correction</span></div>`;
  if (box.classList.contains('in')) box.querySelectorAll('[data-count]').forEach(countUp);
  chart('c-trend', { type: 'bar', data: { labels: ['Improving', 'Stable', 'Declining'], datasets: [{ data: [t.Improving || 0, t.Stable || 0, t.Declining || 0],
    backgroundColor: [C.cash, C.avg, C.hit], borderRadius: 3, maxBarThickness: 70 }] },
    options: opts({ scales: { x: ax('', { grid: { display: false }, ticks: { color: C.paper } }), y: ax('Players') } }) });
  const v = d.players.filter(p => p.sw >= 20 && p.sa != null).map(p => p.sa), bins = [];
  for (let b = 82.5; b < 120; b += 2.5) bins.push(b);
  chart('c-hist', { type: 'bar', data: { labels: bins.map(b => f(b, 1)), datasets: [{ data: bins.map(b => v.filter(x => x >= b && x < b + 2.5).length),
    backgroundColor: C.cash, borderRadius: 2, categoryPercentage: 1, barPercentage: .9 }] },
    options: opts({ scales: { x: ax('Average Skill Index over the window', { grid: { display: false } }), y: ax('Players') },
      plugins: { legend: { display: false }, tooltip: { callbacks: { title: it => `${it[0].label} to ${f(+it[0].label + 2.5, 1)}`, label: i => `${i.raw} players` } } } }) });
}

/* ================= three games ================= */
async function games() {
  const x = await cross(), G = ['csgo', 'cs2', 'valorant'], by = Object.fromEntries(x.comparison.map(r => [r.game, r]));
  const rows = [['Player-rounds', r => n0(r.player_rounds)], ['Players', r => n0(r.players)], ['Players with a full 50-match window', r => n0(r.players_full_50)],
    ['Round-winner AUC from actions', r => f(r.impact_auc_oof, 3)], ['Round-winner AUC from economy only', r => f(r.economy_only_auc, 3)], ['Impact explained by money (R²)', r => f(100 * r.expected_impact_r2, 1) + '%'],
    ['Kill and death, win-% points', r => `${f(r.w_kill, 1, true)} and ${f(r.w_death, 1, true)}`], ['Plant and defuse', r => Math.abs(r.w_plant) < .01 ? 'not in data' : `${f(r.w_plant, 1, true)} and ${f(r.w_defuse, 1, true)}`],
    ['Good line, by role', r => r.good_threshold_range.replace(' to ', ' to ')], ['Change points after correction', r => n0(r.change_points_fdr)]];
  $('#cg-table').innerHTML = `<table><thead><tr><th></th>${G.map(g => `<th class="n">${GN[g]}</th>`).join('')}</tr></thead><tbody>${
    rows.map(([l, fn]) => `<tr><td>${l}</td>${G.map(g => `<td class="n">${fn(by[g])}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
  const own = Object.fromEntries(G.map(g => [g, x.transfer.find(t => t.train === g)[g]]));
  $('#tr-table').innerHTML = `<table><thead><tr><th>Trained on</th>${G.map(g => `<th class="n">Tested on ${GN[g]}</th>`).join('')}</tr></thead><tbody>${
    ['csgo', 'cs2', 'valorant', 'pooled'].map(tr => x.transfer.find(t => t.train === tr)).map(r => `<tr><td><b>${GN[r.train] || 'All three'}</b></td>${G.map(g =>
      `<td class="n" title="${f(100 * r[g] / own[g], 0)}% of ${GN[g]}'s own accuracy" style="${r.train === g ? 'color:' + C.cash : ''}">${f(r[g], 4)}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
  const pts = { Good: [], Average: [], Low: [] }; x.wpa.players.forEach(p => pts[p[4]]?.push({ x: p[2], y: p[3], p }));
  chart('c-wpa', { type: 'scatter', data: { datasets: ['Average', 'Low', 'Good'].map(k => ({ label: k, data: pts[k], backgroundColor: TIER[k], pointRadius: 4.5, pointHoverRadius: 8, pointBorderColor: C.gun2, pointBorderWidth: 1 })) },
    options: opts({ scales: { x: ax('From round outcomes (this project)'), y: ax('From event-level win probability') },
      plugins: { legend: { display: false }, tooltip: { callbacks: { title: it => it[0].raw.p[0], label: i => { const p = i.raw.p; return [`${p[1]}`, `outcome-based ${f(p[2], 2, true)}, event-level ${f(p[3], 2, true)}`]; } } } } }) });
  const s = x.wpa.summary;
  $('#wpa-foot').textContent = `267 CS2 players with full demo data. Correlation r = ${f(s.player_level_pearson_ee, 2)}; ${f(s.tier_agreement_pct, 0)}% get the same tier, and ${f(s.opposite_tiers_pct, 1)}% land in opposite tiers.`;
}

/* ================= wiring ================= */
async function renderGame() {
  const d = await game(S.game);
  ledger(d); money(d); tiers(d); players(d); form(d);
}
document.querySelectorAll('.switch button').forEach(b => b.addEventListener('click', () => {
  document.querySelectorAll('.switch button').forEach(x => x.setAttribute('aria-checked', String(x === b)));
  S.game = b.dataset.game; S.sel = null; renderGame().then(() => watch());
}));
window.addEventListener('DOMContentLoaded', async () => {
  Chart.defaults.font.family = '"Archivo Var", "Archivo", system-ui, sans-serif'; Chart.defaults.font.size = 13; Chart.defaults.color = C.dust;
  heroFx(); replay(); await renderGame(); await roles(); await games(); watch();
  const links = [...document.querySelectorAll('.bar nav a')];
  const io = new IntersectionObserver(es => es.forEach(e => { if (e.isIntersecting) links.forEach(a => a.classList.toggle('on', a.getAttribute('href') === '#' + e.target.id)); }), { rootMargin: '-45% 0px -50% 0px' });
  document.querySelectorAll('section.sec').forEach(s => io.observe(s));
});
