// Portfolio tool v2: dashboard, holdings, trade ledger, reconciliation checks. Replaces the old PORT tab.
(() => {
const $ = (id) => document.getElementById(id);
const S = { tab: 'dash', ov: null, hist: null, charts: {}, sort: { k: 'weight', d: -1 }, filter: '' };
const css = `
.pf{display:flex;flex-direction:column;flex:1;min-width:0;min-height:0}
.pf-body{flex:1;min-height:0;overflow-y:auto;overflow-x:hidden;padding:12px;display:flex;flex-direction:column;gap:12px}
.pf-kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px}
.pf-row{display:grid;grid-template-columns:minmax(280px,1fr) minmax(300px,1fr);gap:12px}
.pf-row.three{grid-template-columns:1fr 1.4fr}
@media(max-width:1000px){.pf-row,.pf-row.three{grid-template-columns:1fr}}
.pf-chart{position:relative;height:300px}
.pf-tbl{width:100%;border-collapse:collapse;font-size:11px}
.pf-tbl th{position:sticky;top:0;background:var(--bg-2);cursor:pointer;white-space:nowrap;padding:8px;text-align:right;color:var(--text-dim);font-size:9px;letter-spacing:.1em;text-transform:uppercase;font-weight:500;border-bottom:1px solid var(--border)}
.pf-tbl th:first-child,.pf-tbl td:first-child{text-align:left}
.pf-tbl td{padding:7px 8px;text-align:right;border-bottom:1px solid var(--border);white-space:nowrap}
.pf-tbl tr:hover td{background:var(--bg-3)}
.pf-tbl td.tk{color:var(--accent);font-weight:500}
.pf-tbl input,.pf-tbl select{width:78px;padding:3px 6px;font-size:11px;text-align:right}
.pf-tbl select{width:130px;text-align:left}
.pf-form{display:flex;flex-wrap:wrap;gap:8px;align-items:end}
.pf-form label{display:flex;flex-direction:column;gap:3px;margin:0}
.pf-form input,.pf-form select{width:120px;margin:0}
.pf-chk{display:flex;align-items:center;gap:8px;padding:6px 10px;border-bottom:1px solid var(--border)}
.pf-dot{width:8px;height:8px;border-radius:50%;flex-shrink:0}
.pf-msg{min-height:16px;color:var(--text-dim);font-size:11px}
.pf-stat{display:flex;gap:18px;flex-wrap:wrap;margin-top:8px;color:var(--text-dim);font-size:11px}
.pf-stat b{color:var(--text);font-weight:500}
.pf-bad{color:var(--red)}
.pf-b{padding:3px 10px;font-size:9px}
.pf-b.buy{background:var(--green);color:#04130c;background-image:none}
.pf-b.sell{background:var(--red);color:#1a0505;background-image:none}
`;
const st = document.createElement('style'); st.textContent = css; document.head.appendChild(st);
const usd = (n, d = 2) => n == null ? '—' : (n < 0 ? '-$' : '$') + Math.abs(n).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
const pc = (n, d = 2) => n == null ? '—' : (n * 100).toFixed(d) + '%';
const num = (n, d = 0) => n == null ? '—' : Number(n).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
const cls = (n) => n > 0 ? 'up' : n < 0 ? 'down' : 'flat';
const sgn = (n, f) => n == null ? '—' : (n > 0 ? '+' : '') + f(n);
async function api(path, opts) {
  const r = await fetch(location.origin + '/api/pf' + path, opts && { headers: { 'Content-Type': 'application/json' }, ...opts });
  const b = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(b.detail || r.status);
  return b;
}
const TABS = [['dash', 'DASHBOARD'], ['hold', 'HOLDINGS'], ['trades', 'TRADES'], ['stats', 'STATS'], ['checks', 'CHECKS']];
const PAL = ['#f5b83d', '#60a5fa', '#34d399', '#f87171', '#a78bfa', '#2dd4bf', '#fb923c', '#94a3b8', '#f472b6', '#facc15', '#475569'];

function mount() {
  const page = $('page-portfolio');
  page.innerHTML = `<div class="pf"><div class="panel-tabs" id="pf-tabs"></div><div class="pf-body" id="pf-body"></div></div>`;
  drawTabs();
}
function drawTabs() {
  $('pf-tabs').innerHTML = TABS.map(([k, l]) => `<div class="panel-tab ${S.tab === k ? 'active' : ''}" data-k="${k}">${l}</div>`).join('') +
    `<div style="flex:1"></div><div class="panel-tab" id="pf-refresh">REFRESH</div>`;
  $('pf-tabs').onclick = (e) => {
    if (e.target.id === 'pf-refresh') return load(true);
    const k = e.target.dataset.k; if (k) { S.tab = k; drawTabs(); render(); }
  };
}
async function load(force) {
  const body = $('pf-body');
  if (!S.ov || force) body.innerHTML = '<div class="loading" style="height:200px"><div class="spinner"></div>LOADING PORTFOLIO…</div>';
  try {
    S.ov = await api('/overview');
    render();
    api('/history').then((h) => { S.hist = h; if (S.tab === 'dash') drawHistory(); }).catch(() => {});
  } catch (e) { body.innerHTML = `<div class="pf-bad" style="padding:20px">Failed to load portfolio: ${e.message}</div>`; }
}
function render() {
  if (!S.ov) return;
  Object.values(S.charts).forEach((c) => c && c.destroy()); S.charts = {};
  (S.tab === 'dash' ? rDash : window.PF.tabs[S.tab])();
}
const kpi = (l, v, c, sub) => `<div class="summary-box"><div class="s-label">${l}</div><div class="s-value ${c || ''}" style="font-size:18px">${v}</div>${sub ? `<div style="font-size:10px;color:var(--text-dim);margin-top:2px">${sub}</div>` : ''}</div>`;

function rDash() {
  const { summary: s, dashboard: d, config } = S.ov;
  $('pf-body').innerHTML = `
  <div class="pf-kpis">
    ${kpi('Total Balance', usd(s.value), '', 'since ' + config.inception)}
    ${kpi('Return', sgn(s.total_return, pc), cls(s.gain), sgn(s.gain, usd))}
    ${kpi('Available to Trade', usd(s.cash), '', pc(s.cash_pct) + ' of portfolio')}
    ${kpi('Holdings', s.n_holdings, '', usd(s.holdings_mv) + ' market value')}
    ${kpi('Realized', sgn(s.realized, usd), cls(s.realized))}
    ${kpi('Unrealized', sgn(s.unrealized, usd), cls(s.unrealized))}
    ${kpi('Return on Invested', sgn(s.return_on_cost, pc), cls(s.return_on_cost), 'total gain / ' + usd(s.invested_total) + ' total bought')}
    ${kpi('Largest Position', pc(s.largest_position), '', 'gross exposure ' + pc(s.gross_exposure, 1))}
  </div>
  <div class="card"><div class="card-header"><span class="card-title">Performance vs benchmarks (rebased to initial capital)</span><span class="card-badge" id="pf-hstat"></span></div>
    <div class="pf-chart" style="height:320px"><canvas id="pf-hist"></canvas></div></div>
  <div class="pf-row three">
    <div class="card"><div class="card-header"><span class="card-title">Top 10 holdings by allocation</span></div><div class="pf-chart"><canvas id="pf-top"></canvas></div></div>
    <div class="card"><div class="card-header"><span class="card-title">Holdings by coverage group</span></div>
      <div class="pf-chart" style="height:230px"><canvas id="pf-grp"></canvas></div>
      <table class="pf-tbl"><thead><tr><th>Group</th><th>#</th><th>Weight</th><th>Avg return</th><th>Return on cost</th></tr></thead><tbody>
      ${d.groups.map((g) => `<tr><td>${g.group}</td><td>${g.n}</td><td>${pc(g.weight, 1)}</td><td class="${cls(g.avg_return)}">${sgn(g.avg_return, pc)}</td><td class="${cls(g.return)}">${sgn(g.return, pc)}</td></tr>`).join('')}
      </tbody></table></div>
  </div>`;
  const labels = d.top.map((x) => x.ticker).concat(d.other > 0.0005 ? ['Other'] : []);
  const vals = d.top.map((x) => x.weight * 100).concat(d.other > 0.0005 ? [d.other * 100] : []);
  S.charts.top = new Chart($('pf-top'), { type: 'doughnut', data: { labels, datasets: [{ data: vals, backgroundColor: PAL, borderColor: '#10151d', borderWidth: 2 }] },
    options: { responsive: true, maintainAspectRatio: false, cutout: '58%', plugins: { legend: { position: 'right', labels: { color: '#8190a5', font: { size: 10 }, boxWidth: 10 } },
      tooltip: { callbacks: { label: (c) => ` ${c.label}: ${c.parsed.toFixed(1)}%` } } } } });
  S.charts.grp = new Chart($('pf-grp'), { type: 'pie', data: { labels: d.groups.map((g) => g.group), datasets: [{ data: d.groups.map((g) => g.weight * 100), backgroundColor: PAL, borderColor: '#10151d', borderWidth: 2 }] },
    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { position: 'right', labels: { color: '#8190a5', font: { size: 10 }, boxWidth: 10 } },
      tooltip: { callbacks: { label: (c) => ` ${c.label}: ${c.parsed.toFixed(1)}%` } } } } });
  if (S.hist) drawHistory();
}
function drawHistory() {
  const c = $('pf-hist'); if (!c || !S.hist) return;
  const h = S.hist, cols = { 'Portfolio': '#f5b83d', 'S&P 500': '#60a5fa', 'NASDAQ': '#a78bfa', 'TSX': '#34d399' };
  if (S.charts.hist) S.charts.hist.destroy();
  S.charts.hist = new Chart(c, { type: 'line', data: { labels: h.dates, datasets: Object.entries(h.series).map(([k, v]) => ({ label: k, data: v, borderColor: cols[k] || '#94a3b8', borderWidth: k === 'Portfolio' ? 2.2 : 1.2, pointRadius: 0, tension: .15, spanGaps: true })) },
    options: { responsive: true, maintainAspectRatio: false, interaction: { mode: 'index', intersect: false }, animation: false,
      plugins: { legend: { labels: { color: '#8190a5', font: { size: 10 }, boxWidth: 10 } }, tooltip: { callbacks: { label: (x) => ` ${x.dataset.label}: ${usd(x.parsed.y, 0)}` } } },
      scales: { x: { ticks: { color: '#8190a5', maxTicksLimit: 8, font: { size: 9 } }, grid: { color: '#1c2430' } }, y: { ticks: { color: '#8190a5', callback: (v) => usd(v, 0), font: { size: 9 } }, grid: { color: '#1c2430' } } } } });
  const t = h.stats; $('pf-hstat').textContent = `${t.days} days · max drawdown ${pc(t.max_drawdown, 1)} · best day ${sgn(t.best_day, (x) => pc(x, 1))} · worst ${pc(t.worst_day, 1)}`;
}
window.PF = { load, S, $, usd, pc, num, cls, sgn, api, kpi, render, mount };
mount();
})();
