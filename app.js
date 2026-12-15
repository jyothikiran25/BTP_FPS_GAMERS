/* Economic Performance Analysis — static site (data in ./data, built from the repo CSVs) */
const CSS = getComputedStyle(document.documentElement);
const V = n => CSS.getPropertyValue(n).trim();
const COL = { s1: V('--series-1'), s2: V('--series-2'), s3: V('--series-3'), s4: V('--series-4'), s5: V('--series-5'),
  good: V('--good'), avg: V('--avg'), low: V('--low'), txt: V('--text-primary'), txt2: V('--text-secondary'), grid: '#2a2b2f', accent: V('--accent') };
const TIER = { Good: COL.good, Average: COL.avg, Low: COL.low };
const ROLE_COL = { 'Entry Fragger': COL.s1, 'AWPer': COL.s2, 'Support': COL.s3, 'Lurker': COL.s4, 'Anchor': COL.s5,
  'Duelist': COL.s1, 'Initiator': COL.s2, 'Controller': COL.s3, 'Sentinel': COL.s4 };
const ROLE_ORDER = { csgo: ['Entry Fragger', 'AWPer', 'Support', 'Lurker', 'Anchor'], cs2: ['Entry Fragger', 'AWPer', 'Support', 'Lurker', 'Anchor'],
  valorant: ['Duelist', 'Initiator', 'Controller', 'Sentinel'] };
const GNAME = { csgo: 'CS:GO', cs2: 'CS2', valorant: 'VALORANT' };
const BUY_ORDER = ['pistol', 'eco', 'force', 'full'];

const state = { game: 'csgo', data: {}, tl: {}, cross: null, charts: {}, sel: null, page: 'overview' };
const $ = s => document.querySelector(s);
const fmt = (x, d = 2, sign = false) => x == null || isNaN(x) ? '–' : (sign && x > 0 ? '+' : '') + Number(x).toFixed(d);
const int = x => x == null ? '–' : Number(x).toLocaleString('en-US');
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

async function load(game) {
  if (!state.data[game]) state.data[game] = await (await fetch(`data/${game}.json`)).json();
  return state.data[game];
}
async function loadTl(game) {
  if (!state.tl[game]) state.tl[game] = await (await fetch(`data/${game}_timelines.json`)).json();
  return state.tl[game];
}
async function loadCross() { if (!state.cross) state.cross = await (await fetch('data/cross.json')).json(); return state.cross; }

function chart(id, cfg) {
  if (state.charts[id]) state.charts[id].destroy();
  const el = document.getElementById(id); if (!el) return;
  state.charts[id] = new Chart(el, cfg);
}
function baseOpts(extra = {}) {
  return Object.assign({ responsive: true, maintainAspectRatio: false, animation: { duration: 250 }, transitions: { resize: { animation: { duration: 0 } } },
    plugins: { legend: { display: false }, tooltip: { backgroundColor: '#000', borderColor: '#333', borderWidth: 1, padding: 10 } } }, extra);
}
function axis(title, extra = {}) {
  return Object.assign({ grid: { color: COL.grid, drawTicks: false }, border: { display: false }, ticks: { color: COL.txt2, padding: 6 },
    title: { display: !!title, text: title, color: COL.txt2 } }, extra);
}

// ------------------------------------------------------------ navigation
function show(page) {
  state.page = page;
  document.querySelectorAll('.page').forEach(p => p.classList.toggle('show', p.id === page));
  document.querySelectorAll('#nav a').forEach(a => a.classList.toggle('active', a.getAttribute('href') === '#' + page));
  render();
  window.scrollTo({ top: 0 });
}
window.addEventListener('hashchange', () => show((location.hash || '#overview').slice(1)));
document.querySelectorAll('.game-switch button').forEach(b => b.addEventListener('click', () => {
  document.querySelectorAll('.game-switch button').forEach(x => x.classList.toggle('on', x === b));
  state.game = b.dataset.game; state.sel = null; render();
}));

async function render() {
  document.querySelectorAll('.gname').forEach(e => e.textContent = '· ' + GNAME[state.game]);
  const d = await load(state.game);
  const fn = { overview: renderOverview, economy: renderEconomy, players: renderPlayers, skill: renderSkill, roles: renderRoles, crossgame: renderCross, method: () => {} }[state.page];
  if (fn) await fn(d);
}

// ------------------------------------------------------------ overview
function renderOverview(d) {
  const c = d.counts, imp = d.impact_model, eco = d.econ_model;
  $('#snapshot').innerHTML = `<table><tbody>
    <tr><td>Player-rounds</td><td class="num">${int(c.player_rounds)}</td></tr>
    <tr><td>Players (all / with 100+ rounds)</td><td class="num">${int(c.players_all)} / ${int(c.players_100)}</td></tr>
    <tr><td>Players with a full 50-match window</td><td class="num">${int(c.full50)}</td></tr>
    <tr><td>Impact model AUC (out-of-fold)</td><td class="num">${fmt(imp.lpm_auc_oof, 3)}</td></tr>
    <tr><td>Economy-only AUC</td><td class="num">${fmt(imp.auc_oof_economy_only, 3)}</td></tr>
    <tr><td>Share of per-round impact explained by economy (R²)</td><td class="num">${fmt(100 * eco.r2_oof, 1)}%</td></tr>
    <tr><td>Above / below expected (95% CI)</td><td class="num">${int(c.sig['above expected (95% CI)'] || 0)} / ${int(c.sig['below expected (95% CI)'] || 0)}</td></tr>
  </tbody></table>`;
  const t = c.tiers;
  chart('c-tiers', { type: 'bar', data: { labels: ['Good', 'Average', 'Low'], datasets: [{ data: [t.Good || 0, t.Average || 0, t.Low || 0],
    backgroundColor: [COL.good, COL.avg, COL.low], borderRadius: 4, maxBarThickness: 60 }] },
    options: baseOpts({ scales: { x: axis(), y: axis('players') } }) });
}

// ------------------------------------------------------------ economy
function jitter(i) { const x = Math.sin(i * 12.9898) * 43758.5453; return (x - Math.floor(x) - 0.5) * 0.56; }
function renderEconomy(d) {
  const roles = ROLE_ORDER[state.game];
  const pts = { Good: [], Average: [], Low: [] };
  d.players.forEach(p => { const ri = roles.indexOf(p.r); if (ri < 0 || !pts[p.tier]) return;
    pts[p.tier].push({ x: ri + jitter(p.i + 1), y: p.es, p }); });
  const ds = ['Average', 'Low', 'Good'].map(k => ({ type: 'scatter', label: k, data: pts[k], backgroundColor: TIER[k] + 'cc',
    pointRadius: state.game === 'valorant' ? 2.5 : 4, pointHoverRadius: 7, pointBorderColor: '#191919', pointBorderWidth: 1 }));
  d.thresholds.forEach(t => { const ri = roles.indexOf(t.main_role); if (ri < 0) return;
    ds.push({ type: 'scatter', showLine: true, label: 'thr', data: [{ x: ri - .4, y: t.p75 }, { x: ri + .4, y: t.p75 }], borderColor: COL.good, borderWidth: 2.5, pointRadius: 0, pointHitRadius: 0 });
    ds.push({ type: 'scatter', showLine: true, label: 'thr', data: [{ x: ri - .4, y: t.p25 }, { x: ri + .4, y: t.p25 }], borderColor: COL.low, borderWidth: 2.5, pointRadius: 0, pointHitRadius: 0 }); });
  chart('c-strip', { type: 'scatter', data: { datasets: ds }, options: baseOpts({
    scales: { x: axis('', { min: -.6, max: roles.length - .4, grid: { display: false }, afterBuildTicks: ax => { ax.ticks = roles.map((_, i) => ({ value: i })); }, ticks: { color: COL.txt, callback: v => roles[v] ?? '' } }),
      y: axis('economic efficiency (win-% pts / round)') },
    plugins: { legend: { display: false }, tooltip: { filter: i => i.dataset.label !== 'thr', callbacks: {
      label: i => { const p = i.raw.p; return [`${p.n}${p.t ? ' (' + p.t + ')' : ''}`, `${p.r} · ${p.tier}`, `EE ${fmt(p.es, 2, true)} · ${int(p.rd)} rounds`]; } } } },
    onClick: (e, els) => { const el = els.find(x => state.charts['c-strip'].data.datasets[x.datasetIndex].label !== 'thr');
      if (el) { const p = state.charts['c-strip'].data.datasets[el.datasetIndex].data[el.index].p; state.sel = p.i; location.hash = '#players'; } } }) });

  $('#thr-table').innerHTML = `<table><thead><tr><th>Role</th><th class="num">Players</th><th class="num">Low ≤</th><th class="num">Median</th><th class="num">Good ≥</th></tr></thead><tbody>${
    roles.map(r => d.thresholds.find(t => t.main_role === r)).filter(Boolean).map(t => `<tr><td>${esc(t.main_role)}</td><td class="num">${t.players}</td>
    <td class="num" style="color:${COL.low}">${fmt(t.p25, 2, true)}</td><td class="num">${fmt(t.median, 2, true)}</td><td class="num" style="color:${COL.good}">${fmt(t.p75, 2, true)}</td></tr>`).join('')}</tbody></table>`;

  const w = d.impact_model.weights_win_prob_points_per_unit;
  const nm = { kills: 'Kill', deaths: 'Death', assists: 'Assist', first_kill: 'Opening kill (bonus)', first_death: 'Opening death (term)', trades: 'Trade kill',
    death_traded: 'Death is traded (extra)', planted_spike: 'Plant', defused_spike: 'Defuse', util_assists: 'Utility assist' };
  const ent = Object.entries(w).filter(([k, v]) => nm[k] && Math.abs(v) > 0.01).sort((a, b) => b[1] - a[1]);
  chart('c-weights', { type: 'bar', data: { labels: ent.map(e => nm[e[0]]), datasets: [{ data: ent.map(e => e[1]),
    backgroundColor: ent.map(e => e[1] >= 0 ? COL.s1 : COL.low), borderRadius: 4, maxBarThickness: 22 }] },
    options: baseOpts({ indexAxis: 'y', scales: { x: axis('win-% points per action'), y: axis('', { grid: { display: false }, ticks: { color: COL.txt } }) },
      plugins: { legend: { display: false }, tooltip: { callbacks: { label: i => `${fmt(i.raw, 1, true)} win-% points` } } } }) });

  const sel = $('#bt-role');
  if (sel.dataset.game !== state.game) { sel.innerHTML = roles.map(r => `<option>${r}</option>`).join(''); sel.dataset.game = state.game; sel.onchange = () => drawBuy(d); }
  drawBuy(d);
  $('#img-spend').src = `assets/${state.game}_spend_vs_impact.png`;
}
function drawBuy(d) {
  const role = $('#bt-role').value;
  const rows = BUY_ORDER.map(b => d.buytype.find(x => x.main_role === role && x.own_buy === b)).filter(Boolean);
  chart('c-buy', { type: 'bar', data: { labels: rows.map(r => r.own_buy), datasets: [
    { label: 'Actual impact', data: rows.map(r => r.mean_rir), backgroundColor: COL.s1, borderRadius: 4, maxBarThickness: 46 },
    { label: 'Expected for that money', data: rows.map(r => r.mean_expected), backgroundColor: COL.s2, borderRadius: 4, maxBarThickness: 46 }] },
    options: baseOpts({ scales: { x: axis('buy type', { grid: { display: false }, ticks: { color: COL.txt } }), y: axis('Round Impact Rating (win-% pts)') },
      plugins: { legend: { display: true, labels: { color: COL.txt2, boxWidth: 12 } }, tooltip: { callbacks: { label: i => `${i.dataset.label}: ${fmt(i.raw, 2, true)}` } } } }) });
  $('#bt-table').innerHTML = `<table><thead><tr><th>Buy</th><th class="num">Rounds</th><th class="num">Mean spend</th><th class="num">Win %</th><th class="num">Actual</th><th class="num">Expected</th></tr></thead><tbody>${
    rows.map(r => `<tr><td>${r.own_buy}</td><td class="num">${int(r.rounds)}</td><td class="num">${int(Math.round(r.mean_spend))}</td><td class="num">${fmt(r.win_pct, 1)}</td><td class="num">${fmt(r.mean_rir, 2, true)}</td><td class="num">${fmt(r.mean_expected, 2, true)}</td></tr>`).join('')}</tbody></table>`;
}

// ------------------------------------------------------------ players
function renderPlayers(d) {
  const roles = ROLE_ORDER[state.game];
  const rs = $('#p-role');
  if (rs.dataset.game !== state.game) {
    rs.innerHTML = '<option value="">All roles</option>' + roles.map(r => `<option>${r}</option>`).join(''); rs.dataset.game = state.game;
    $('#p-list').innerHTML = d.players.map(p => `<option value="${esc(p.n)}">`).join('');
    $('#p-search').value = '';
  }
  ['#p-role', '#p-tier', '#p-sort'].forEach(s => $(s).onchange = () => drawList(d));
  $('#p-search').oninput = () => drawList(d);
  drawList(d);
  if (state.sel == null) state.sel = d.players[0].i;
  drawPlayer(d, state.sel);
}
function drawList(d) {
  const q = $('#p-search').value.trim().toLowerCase(), role = $('#p-role').value, tier = $('#p-tier').value, sort = $('#p-sort').value;
  let L = d.players.filter(p => (!q || p.n.toLowerCase().includes(q) || (p.t || '').toLowerCase().includes(q)) && (!role || p.r === role) && (!tier || p.tier === tier));
  L = L.slice().sort((a, b) => (b[sort] ?? -1e9) - (a[sort] ?? -1e9));
  const shown = L.slice(0, 150);
  $('#p-table').innerHTML = `<table><thead><tr><th>#</th><th>Player</th><th>Role</th><th class="num">EE</th><th>Tier</th></tr></thead><tbody>${
    shown.map((p, k) => `<tr class="click${p.i === state.sel ? ' sel' : ''}" data-i="${p.i}"><td class="muted">${k + 1}</td><td><b>${esc(p.n)}</b><br><span class="muted" style="font-size:12px">${esc(p.t)}</span></td>
    <td style="font-size:13px"><span style="color:${ROLE_COL[p.r] || COL.txt2}">●</span> ${esc(p.r)}${p.igl ? ' · IGL' : ''}</td><td class="num">${fmt(p.es, 2, true)}</td><td><span class="badge ${p.tier}">${p.tier}</span></td></tr>`).join('')}</tbody></table>
    <p class="note" style="padding:0 8px">${L.length} player${L.length === 1 ? '' : 's'} match${L.length > 150 ? ' · showing the first 150' : ''}. Players with 100+ rounds.</p>`;
  document.querySelectorAll('#p-table tr.click').forEach(tr => tr.onclick = () => { state.sel = +tr.dataset.i; drawList(d); drawPlayer(d, state.sel); });
  if (q && L.length && L[0].n.toLowerCase() === q) { state.sel = L[0].i; drawPlayer(d, state.sel); }
}
async function drawPlayer(d, i) {
  const p = d.players.find(x => x.i === i); if (!p) return;
  const thr = d.thresholds.find(t => t.main_role === p.r) || {};
  const sthr = d.skill_thresholds.find(t => t.main_role === p.r) || {};
  // position of EE on a scale spanning the role's spread
  const lo = Math.min(thr.p25 - 1.2 * (thr.p75 - thr.p25), p.es), hi = Math.max(thr.p75 + 1.2 * (thr.p75 - thr.p25), p.es);
  const pos = v => 100 * (v - lo) / (hi - lo);
  const trendTxt = p.tr ? `${p.tr}${p.tc != null ? ` (${fmt(p.tc, 1, true)} over window, p = ${fmt(p.tp, 3)}, FDR q = ${fmt(p.tq, 2)})` : ''}` : '–';
  $('#p-card').innerHTML = `
    <div class="pc-head"><div><div class="pc-name">${esc(p.n)}</div>
      <div class="pc-meta">${esc(p.t || 'no team listed')} · <span style="color:${ROLE_COL[p.r] || COL.txt}">●</span> ${esc(p.r)}${p.igl ? ' · IGL' : ''} · ${int(p.m)} matches · ${int(p.rd)} rounds · ${p.d0 || ''} → ${p.d1 || ''}</div></div>
      <div style="text-align:right"><span class="badge ${p.tier}">${p.tier} economic performer</span><div class="muted" style="font-size:12px;margin-top:6px">${p.pct != null ? 'percentile in role: ' + p.pct : ''}</div></div></div>
    <div class="bar-scale" aria-label="Economic efficiency against role thresholds">
      <div class="track" style="background:linear-gradient(90deg, ${COL.low} 0 ${pos(thr.p25)}%, #555 ${pos(thr.p25)}% ${pos(thr.p75)}%, ${COL.good} ${pos(thr.p75)}% 100%)"></div>
      <div class="mark" style="left:${pos(p.es)}%"></div>
      <div class="lab" style="left:${pos(thr.p25)}%">Low ≤ ${fmt(thr.p25, 2, true)}</div>
      <div class="lab" style="left:${pos(thr.p75)}%">Good ≥ ${fmt(thr.p75, 2, true)}</div>
      <div class="lab" style="left:${pos(p.es)}%;top:-14px;color:#fff;font-weight:700">${fmt(p.es, 2, true)}</div></div>
    <div class="kv">
      <div><b>${fmt(p.es, 2, true)}</b><span>economic efficiency (shrunk), win-% pts/round</span></div>
      <div><b>${fmt(p.lo, 2, true)} … ${fmt(p.hi, 2, true)}</b><span>95% CI · ${esc(p.sig)}</span></div>
      <div><b>${fmt(p.rir, 2, true)}</b><span>actual impact / round (expected ${fmt(p.exp, 2, true)})</span></div>
      <div><b>${fmt(p.ipk, 2, true)}</b><span>impact per $1000 spent</span></div>
      <div><b>${int(p.sp)}</b><span>mean spend / round</span></div>
      <div><b>${fmt(p.fb, 0)}% · ${fmt(p.fo, 0)}% · ${fmt(p.eb, 0)}%</b><span>full · force · eco rounds</span></div>
      <div><b>${fmt(p.eef, 2, true)} / ${fmt(p.eeo, 2, true)} / ${fmt(p.eee, 2, true)}</b><span>EE on full / force / eco</span></div>
      <div><b>${fmt(p.w, 1)}%</b><span>round win rate</span></div>
    </div>
    <h3>Skill over the last ${p.sw || 0} match${p.sw === 1 ? '' : 'es'}</h3>
    <div class="kv">
      <div><b>${fmt(p.sa, 1)}</b><span>skill average (100 = role avg) · ${esc(p.lvl || '')}</span></div>
      <div><b>${fmt(p.sl, 1)} … ${fmt(p.sh, 1)}</b><span>95% CI of the average</span></div>
      <div><b>${fmt(p.ew, 1)}</b><span>latest weighted form (EWMA)</span></div>
      <div><b>${fmt(p.fc, 1, true)}</b><span>recent vs early form</span></div>
    </div>
    <p class="muted" style="margin:0 0 8px">Trend: ${esc(trendTxt)} · Change point: ${p.cp ? 'flagged before correction' : 'none'}${p.cq != null ? ` (FDR q = ${fmt(p.cq, 2)})` : ''}</p>
    <div class="chart-box md"><canvas id="c-tl" role="img" aria-label="Skill Index per match with rolling average and EWMA"></canvas></div>`;
  const tl = (await loadTl(state.game))[String(p.i)];
  if (!tl) return;
  const n = tl.s.length, labels = tl.s.map((_, k) => k + 1);
  const flat = v => labels.map(() => v);
  chart('c-tl', { type: 'line', data: { labels, datasets: [
    { label: 'Match Skill Index', data: tl.s, showLine: false, pointRadius: 4, pointBackgroundColor: '#8a8a8a', pointBorderColor: '#191919', borderColor: '#8a8a8a' },
    { label: '10-match rolling average', data: tl.ro, borderColor: COL.s1, borderWidth: 2, pointRadius: 0, tension: .25, spanGaps: true },
    { label: 'EWMA form', data: tl.ew, borderColor: COL.s2, borderWidth: 2, pointRadius: 0, tension: .25 },
    { label: 'Role Good line', data: flat(sthr.skill_good_threshold), borderColor: COL.good, borderDash: [5, 4], borderWidth: 1.5, pointRadius: 0 },
    { label: 'Role Low line', data: flat(sthr.skill_low_threshold), borderColor: COL.low, borderDash: [5, 4], borderWidth: 1.5, pointRadius: 0 }] },
    options: baseOpts({ interaction: { mode: 'index', intersect: false },
      scales: { x: axis('match in window', { grid: { display: false } }), y: axis('Skill Index') },
      plugins: { legend: { display: true, labels: { color: COL.txt2, boxWidth: 12 } }, tooltip: { callbacks: {
        title: it => { const k = it[0].dataIndex; return `Match ${k + 1} · ${tl.d[k]} · ${tl.mp[k] || ''}`; },
        afterTitle: it => { const k = it[0].dataIndex; return `K/D ${tl.k[k]}/${tl.de[k]} · EE ${fmt(tl.ee[k], 2, true)}`; },
        label: i => i.datasetIndex > 2 ? null : `${i.dataset.label}: ${fmt(i.raw, 1)}` } } } }) });
}

// ------------------------------------------------------------ skill
function renderSkill(d) {
  const c = d.counts, t = c.trend || {};
  $('#skill-tiles').innerHTML = `
    <div class="tile"><div class="big">${int(c.n20)}</div><div class="lbl">players with 20+ matches in window</div></div>
    <div class="tile"><div class="big">${int(c.full50)}</div><div class="lbl">players with a full 50-match window</div></div>
    <div class="tile"><div class="big">${int((t.Improving || 0) + (t.Declining || 0))}</div><div class="lbl">trends flagged before correction</div></div>
    <div class="tile"><div class="big">${int(c.cp_uncorrected)}</div><div class="lbl">change points flagged before correction</div></div>
    <div class="tile"><div class="big">${int(c.cp_fdr)}</div><div class="lbl">change points after FDR correction</div></div>`;
  chart('c-trend', { type: 'bar', data: { labels: ['Improving', 'Stable', 'Declining'], datasets: [{ data: [t.Improving || 0, t.Stable || 0, t.Declining || 0],
    backgroundColor: [COL.good, COL.avg, COL.low], borderRadius: 4, maxBarThickness: 60 }] }, options: baseOpts({ scales: { x: axis('', { grid: { display: false }, ticks: { color: COL.txt } }), y: axis('players') } }) });
  const vals = d.players.filter(p => p.sw >= 20 && p.sa != null).map(p => p.sa);
  const bins = []; for (let b = 80; b < 120; b += 2.5) bins.push(b);
  const counts = bins.map(b => vals.filter(v => v >= b && v < b + 2.5).length);
  chart('c-skillhist', { type: 'bar', data: { labels: bins.map(b => b.toFixed(1)), datasets: [{ data: counts, backgroundColor: COL.s1, borderRadius: 3, categoryPercentage: 1, barPercentage: .92 }] },
    options: baseOpts({ scales: { x: axis('window-average Skill Index', { grid: { display: false } }), y: axis('players') },
      plugins: { legend: { display: false }, tooltip: { callbacks: { title: it => `${it[0].label} – ${(+it[0].label + 2.5).toFixed(1)}`, label: i => `${i.raw} players` } } } }) });
}

// ------------------------------------------------------------ roles
const ROLE_TEXT = {
  csgo: [['Entry Fragger', 'First through the door on attack: takes the opening duel to make space.', 'Rule: ≥25% of team opening duels / highest entry share'],
    ['AWPer', 'The team sniper with the most expensive gun ($4,750); holds long angles and gets picks.', 'Rule: AWP in hand in ≥40% of rounds'],
    ['Support', 'Throws flashes, smokes and molotovs for teammates and trades kills.', 'Rule: everyone else; split by a support score'],
    ['Lurker', 'Plays alone away from the team to catch rotations and gather information.', 'Rule: ≥1.25× team median distance to teammates in first 60 s'],
    ['Anchor', 'Holds one bombsite on defence, often alone, until help rotates in.', 'Rule: within 700 units of a site in ≥50% of samples at 15–35 s'],
    ['IGL (flag)', 'In-game leader who calls strategy; also plays one of the roles above.', 'Rule: list of 27 known IGLs (pley.gg 2026)']],
  valorant: [['Duelist', 'Takes first contact and entry kills.', 'Role from the most-played agent'], ['Initiator', 'Gathers information and sets up fights with abilities.', 'Role from the most-played agent'],
    ['Controller', 'Blocks vision with smokes and controls space.', 'Role from the most-played agent'], ['Sentinel', 'Locks down sites and watches flanks.', 'Role from the most-played agent']] };
async function renderRoles(d) {
  const txt = ROLE_TEXT[state.game === 'valorant' ? 'valorant' : 'csgo'];
  $('#role-cards').innerHTML = txt.map(r => `<div class="card role-card"><h3><span style="color:${ROLE_COL[r[0]] || COL.accent}">●</span> ${r[0]}</h3><p>${r[1]}</p><div class="rule">${r[2]}</div></div>`).join('');
  const x = await loadCross();
  const cols = x.role_medians.columns, rows = x.role_medians.rows;
  const get = (param, role) => { const r = rows.find(r => r[0] === param); return r ? r[cols.indexOf(role)] : null; };
  const SIG = [['AWPer', 'awp_usage_pct', 'AWP usage (% of rounds)', '%'], ['Entry Fragger', 'entry_first_engagement_pct', 'first engagements (% of rounds)', '%'],
    ['Lurker', 'lurk_avg_dist_teammates', 'distance to teammates (units)', ''], ['Lurker', 'lurk_time_away_pct', 'time away from team', '%'],
    ['Anchor', 'anchor_site_occupancy_pct', 'site occupancy at 15–35 s', '%'], ['Support (utility)', 'sup_flashes_per_round', 'flashes thrown per round', ''],
    ['AWPer', 'cost_per_kill', 'cost per kill ($)', '']];
  const roleCols = cols.filter(c => c !== 'Unnamed: 0' && c !== 'nan');
  $('#sig-table').innerHTML = `<table><thead><tr><th>Signature parameter</th>${roleCols.map(r => `<th class="num">${esc(r)}</th>`).join('')}</tr></thead><tbody>${
    SIG.map(([role, param, label, u]) => `<tr><td>${label}</td>${roleCols.map(rc => { const v = get(param, rc); const hl = rc === role;
      return `<td class="num" style="${hl ? `color:${COL.accent};font-weight:700` : ''}">${v == null ? '–' : (param === 'cost_per_kill' ? '$' + int(Math.round(v)) : fmt(v, v > 50 ? 0 : (v < 5 ? 2 : 1)) + u)}</td>`; }).join('')}</tr>`).join('')}</tbody></table>
    <p class="note">Highlighted cell = the role the parameter defines. Medians from <code>role_parameter_medians_100plus.csv</code>.</p>`;
  const roles = ROLE_ORDER[state.game];
  chart('c-roles', { type: 'bar', data: { labels: roles, datasets: [{ data: roles.map(r => d.counts.roles[r] || 0), backgroundColor: roles.map(r => ROLE_COL[r]), borderRadius: 4, maxBarThickness: 60 }] },
    options: baseOpts({ scales: { x: axis('', { grid: { display: false }, ticks: { color: COL.txt } }), y: axis('players with 100+ rounds') } }) });
}

// ------------------------------------------------------------ cross game
async function renderCross() {
  const x = await loadCross();
  const G = ['csgo', 'cs2', 'valorant'], byG = Object.fromEntries(x.comparison.map(r => [r.game, r]));
  const rows = [['Player-rounds', r => int(r.player_rounds)], ['Players', r => int(r.players)], ['Players with full 50-match window', r => int(r.players_full_50)],
    ['Impact model AUC', r => fmt(r.impact_auc_oof, 3)], ['Economy-only AUC', r => fmt(r.economy_only_auc, 3)], ['Expected-impact R²', r => fmt(r.expected_impact_r2, 3)],
    ['Kill / death weight (win-% pts)', r => `${fmt(r.w_kill, 1, true)} / ${fmt(r.w_death, 1, true)}`], ['Opening kill (net)', r => fmt(r.w_opening_kill_net, 1, true)],
    ['Plant / defuse weight', r => Math.abs(r.w_plant) < .01 ? 'n/a*' : `${fmt(r.w_plant, 1, true)} / ${fmt(r.w_defuse, 1, true)}`],
    ['Good threshold range', r => r.good_threshold_range], ['Low threshold range', r => r.low_threshold_range], ['Change points after FDR', r => int(r.change_points_fdr)]];
  $('#cg-table').innerHTML = `<table><thead><tr><th></th>${G.map(g => `<th class="num">${GNAME[g]}</th>`).join('')}</tr></thead><tbody>${
    rows.map(([l, f]) => `<tr><td>${l}</td>${G.map(g => `<td class="num">${byG[g] ? f(byG[g]) : '–'}</td>`).join('')}</tr>`).join('')}</tbody></table>
    <p class="note">*The HLTV CS2 round table has no plant/defuse events.</p>`;
  $('#tr-table').innerHTML = `<table><thead><tr><th>Train ↓ / Test →</th>${G.map(g => `<th class="num">${GNAME[g]}</th>`).join('')}</tr></thead><tbody>${
    x.transfer.map(r => `<tr><td><b>${GNAME[r.train] || 'Pooled'}</b></td>${G.map(g => { const own = x.transfer.find(t => t.train === g)[g];
      return `<td class="num" title="${fmt(100 * r[g] / own, 0)}% of same-game accuracy">${fmt(r[g], 4)}</td>`; }).join('')}</tr>`).join('')}</tbody></table>`;
  $('#wp-table').innerHTML = `<table><thead><tr><th>Model</th><th class="num">AUC</th><th class="num">Log loss</th><th class="num">ECE</th></tr></thead><tbody>${
    x.wp_model.map(r => `<tr><td>${esc(r.model)}</td><td class="num">${fmt(r.auc, 3)}</td><td class="num">${fmt(r.log_loss, 3)}</td><td class="num">${fmt(r.ece_10bins, 3)}</td></tr>`).join('')}</tbody></table>`;
  const pts = { Good: [], Average: [], Low: [] };
  x.wpa.players.forEach(p => pts[p[4]] && pts[p[4]].push({ x: p[2], y: p[3], p }));
  chart('c-wpa', { type: 'scatter', data: { datasets: ['Average', 'Low', 'Good'].map(k => ({ label: k, data: pts[k], backgroundColor: TIER[k] + 'dd',
    pointRadius: 5, pointHoverRadius: 8, pointBorderColor: '#191919', pointBorderWidth: 1 })) },
    options: baseOpts({ scales: { x: axis('EE — outcome-based Round Impact Rating (win-% pts/round)'), y: axis('EE — event-level WPA (win-% pts/round)') },
      plugins: { legend: { display: false }, tooltip: { callbacks: { label: i => { const p = i.raw.p; return [`${p[0]} · ${p[1]}`, `outcome ${fmt(p[2], 2, true)} · WPA ${fmt(p[3], 2, true)}`, `tiers: ${p[5]} (outcome) / ${p[4]} (WPA)`]; } } } } }) });
  const s = x.wpa.summary;
  $('#wpa-stats').innerHTML = `<div><b>r = ${fmt(s.player_level_pearson_ee, 2)}</b><span>economic efficiency correlation</span></div>
    <div><b>${fmt(s.tier_agreement_pct, 0)}%</b><span>same tier (Cohen's κ ${fmt(s.tier_cohen_kappa, 2)})</span></div>
    <div><b>${fmt(s.opposite_tiers_pct, 1)}%</b><span>opposite tiers (Good vs Low)</span></div>
    <div><b>${fmt(s.outcome_rir_mean_won_rounds - s.outcome_rir_mean_lost_rounds, 1)} vs ${fmt(s.event_wpa_mean_won_rounds - s.event_wpa_mean_lost_rounds, 1)}</b><span>won − lost round gap: outcome vs WPA</span></div>`;
}

// ------------------------------------------------------------ start
window.addEventListener('DOMContentLoaded', () => {
  Chart.defaults.color = COL.txt2; Chart.defaults.font.family = getComputedStyle(document.body).fontFamily; Chart.defaults.borderColor = COL.grid;
  show((location.hash || '#overview').slice(1));
});
