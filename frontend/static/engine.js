// Valuation engine page: assumptions in, probability densities, polytope, options and audit out.
(() => {
const css = `
.eng{font-family:var(--mono);font-size:11px;display:flex;flex-direction:column;gap:10px}
.eng-bar{display:flex;flex-wrap:wrap;gap:8px;align-items:end;padding:12px;border:1px solid var(--border);border-radius:var(--r);background:var(--bg-2)}
.eng-bar label{display:flex;flex-direction:column;gap:2px;font-size:9px;letter-spacing:1px;color:var(--text-dim);text-transform:uppercase}
.eng-bar input[type=text],.eng-bar input[type=number],.eng-bar select{background:var(--bg-2);border:1px solid var(--border);border-radius:var(--r-sm);outline:none;color:var(--text);padding:6px 8px;font-family:var(--mono);font-size:12px;width:86px}.eng-bar input:focus,.eng-assume input:focus{border-color:var(--accent)}
.eng-chk{flex-direction:row!important;align-items:center;gap:4px!important}
.eng-main{display:grid;grid-template-columns:minmax(330px,420px) 1fr;gap:10px;align-items:start}
@media(max-width:1000px){.eng-main{grid-template-columns:1fr}}
.eng-assume,.eng-out{border:1px solid var(--border);border-radius:var(--r);background:var(--bg-2);padding:14px 16px;min-width:0}
.eng-assume{max-height:80vh;overflow:auto}
.eng-assume table{width:100%;border-collapse:collapse}
.eng-assume th{font-size:9px;color:var(--text-dim);text-align:right;padding:2px 3px;position:sticky;top:0;background:var(--bg-1)}
.eng-assume td{padding:1px 2px;border-bottom:1px solid var(--border)}
.eng-assume td.nm{font-size:10px;max-width:130px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.eng-assume input{width:62px;background:var(--bg-2);border:1px solid var(--border);color:var(--text);font-family:var(--mono);font-size:10px;padding:2px;text-align:right}
.eng-assume tr.chg input{border-color:var(--accent);color:var(--accent)}
.eng-tabs{display:flex;border-bottom:1px solid var(--border);margin-bottom:12px;flex-wrap:wrap}
.eng-tab{padding:10px 16px;border-bottom:2px solid transparent;cursor:pointer;color:var(--text-dim);font-size:10px;letter-spacing:1px;text-transform:uppercase;transition:all .15s}.eng-tab:hover{color:var(--text)}
.eng-tab.on{color:var(--accent);border-bottom-color:var(--accent)}
.eng-cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:1px;margin-bottom:10px}
.eng-card{border:1px solid var(--border);border-radius:var(--r);background:var(--bg-2);padding:14px 16px}
.eng-card span{display:block;font-size:8px;letter-spacing:1.5px;color:var(--text-dim);text-transform:uppercase;margin-bottom:6px}
.eng-card b{font-size:20px;font-weight:500;color:var(--text)}
.eng-card small{display:block;color:var(--text-dim);font-size:10px;margin-top:4px}
.eng-plot{height:430px}
.eng-pre{white-space:pre-wrap;font-size:10px;color:var(--text-dim);line-height:1.5}
.eng-t{width:100%;border-collapse:collapse;margin-top:6px}
.eng-t th,.eng-t td{padding:6px 8px;border-bottom:1px solid var(--border);text-align:right}.eng-t th{font-size:9px;letter-spacing:1px;font-weight:500;color:var(--text-dim);text-transform:uppercase}.eng-t tr:hover td{background:var(--bg-3)}
.eng-t th:first-child,.eng-t td:first-child{text-align:left}
.eng-warn{border-left:3px solid var(--accent);padding:8px 10px;margin:6px 0;background:var(--bg-1);border-radius:0 3px 3px 0}
.eng-status{color:var(--text-dim)}
.eng-btn{padding:8px 20px;background:linear-gradient(180deg,#f8c552,#eba723);color:#1a1200;border:none;border-radius:var(--r-sm);font-family:var(--mono);font-size:11px;font-weight:600;letter-spacing:1px;text-transform:uppercase;cursor:pointer;transition:opacity .15s}.eng-btn:hover{opacity:.85}
.eng-btn:disabled{opacity:.5;cursor:wait}
`;
const st = document.createElement('style'); st.textContent = css; document.head.appendChild(st);

const S = { defaults: null, edits: {}, result: null, tab: 'dist', job: null };
const $ = (id) => document.getElementById(id);
const num = (x, d = 2) => (x == null || Number.isNaN(x)) ? '—' : Number(x).toLocaleString('en-CA', { minimumFractionDigits: d, maximumFractionDigits: d });
const usd = (x, d = 2) => x == null ? '—' : '$' + num(x, d);
const pc = (x, d = 1) => x == null ? '—' : (100 * x).toFixed(d) + '%';
const fmtVal = (x) => x == null ? '' : (Math.abs(x) >= 100 ? x.toFixed(1) : Math.abs(x) >= 1 ? x.toFixed(3) : x.toFixed(4));
const PL = { template: 'plotly_dark', paper_bgcolor: '#06080c', plot_bgcolor: '#0b0f15', font: { family: 'IBM Plex Mono, monospace', size: 10, color: '#dde3ec' }, margin: { t: 24, r: 14, b: 44, l: 52 } };

function params() {
  return {
    ticker: $('eng-ticker').value.trim().toUpperCase(),
    years: +$('eng-years').value, draws: +$('eng-draws').value, range_width: +$('eng-width').value,
    wacc_build: $('eng-wacc').checked, per_year: $('eng-peryear').checked, include_options: $('eng-opt').checked,
    correlation: $('eng-corr').value, expiry: $('eng-expiry').value.trim() || null,
    market_price: $('eng-price').value.trim() ? +$('eng-price').value : null,
    overrides: S.edits,
  };
}

async function post(path, body) {
  const r = await fetch(API + path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.detail || (r.status + ' ' + r.statusText));
  return j;
}

function status(msg, warn) { const e = $('eng-status'); e.textContent = msg; e.style.color = warn ? 'var(--red)' : ''; }

function renderAssumptions() {
  const box = $('eng-assume'); const d = S.defaults;
  if (!d) { box.innerHTML = '<div class="eng-pre">Load a ticker to see the assumptions the filings imply. Edit any low / base / high and run again; edited rows turn amber.</div>'; return; }
  const filter = ($('eng-filter') && $('eng-filter').value || '').toLowerCase();
  const rows = d.drivers.filter(r => r.name.toLowerCase().includes(filter)).map(r => {
    const e = S.edits[r.name]; const v = e || [r.low, r.base, r.high];
    const cell = (i) => `<td><input type="number" step="any" data-n="${r.name}" data-i="${i}" value="${v[i]}"></td>`;
    return `<tr class="${e ? 'chg' : ''}" title="${r.source}"><td class="nm">${r.name}</td>${cell(0)}${cell(1)}${cell(2)}</tr>`;
  }).join('');
  box.innerHTML = `<div style="display:flex;gap:6px;margin-bottom:6px"><input id="eng-filter" type="text" placeholder="filter inputs…" style="flex:1;background:var(--bg-2);border:1px solid var(--border);color:var(--text);padding:3px" value="${filter}"><button class="eng-btn" id="eng-reset">RESET</button></div>
  <div class="eng-pre" style="margin-bottom:6px">${d.name || d.ticker}: revenue $${num(d.base_revenue_m, 0)}m, shares ${num(d.shares_m, 1)}m, net debt $${num(d.net_debt_m, 0)}m. ${d.drivers.length} inputs. Hover a row for its source.</div>
  <table><thead><tr><th style="text-align:left">input</th><th>low</th><th>base</th><th>high</th></tr></thead><tbody>${rows}</tbody></table>`;
  box.querySelectorAll('input[data-n]').forEach(inp => inp.addEventListener('change', onEdit));
  $('eng-filter').addEventListener('input', renderAssumptions);
  $('eng-reset').addEventListener('click', () => { S.edits = {}; renderAssumptions(); });
}

function onEdit(ev) {
  const n = ev.target.dataset.n; const row = S.defaults.drivers.find(r => r.name === n);
  const cur = S.edits[n] || [row.low, row.base, row.high];
  cur[+ev.target.dataset.i] = +ev.target.value;
  const [lo, b, hi] = cur;
  if (!(lo <= b && b <= hi)) { status(`${n}: needs low ≤ base ≤ high`, true); }
  else status('');
  const same = lo === row.low && b === row.base && hi === row.high;
  if (same) delete S.edits[n]; else S.edits[n] = cur;
  ev.target.closest('tr').classList.toggle('chg', !same);
}

async function loadDefaults() {
  const p = params(); if (!p.ticker) return;
  status('loading filing-based assumptions…'); S.edits = {};
  try {
    const q = new URLSearchParams({ wacc_build: p.wacc_build, per_year: p.per_year, years: p.years });
    S.defaults = await apiFetch(`/api/engine/defaults/${encodeURIComponent(p.ticker)}?${q}`);
    renderAssumptions(); status(`${S.defaults.ticker}: ${S.defaults.drivers.length} inputs loaded`);
  } catch (e) { status('error: ' + e.message, true); }
}

async function runEngine() {
  const p = params(); if (!p.ticker) return;
  for (const [n, v] of Object.entries(S.edits)) if (!(v[0] <= v[1] && v[1] <= v[2])) { status(`${n}: needs low ≤ base ≤ high`, true); return; }
  $('eng-run').disabled = true; status('starting…');
  try {
    const { job } = await post('/api/engine/jobs', p);
    for (;;) {
      await new Promise(r => setTimeout(r, 1500));
      const j = await apiFetch(`/api/engine/jobs/${job}`);
      if (j.status === 'running') { status(`${j.stage} (${j.elapsed}s)`); continue; }
      if (j.status === 'error') throw new Error(j.error);
      S.result = j.result; status(`done in ${j.elapsed}s`); renderResult(); break;
    }
  } catch (e) { status('error: ' + e.message, true); }
  finally { $('eng-run').disabled = false; }
}
const card = (l, v, n) => `<div class="eng-card"><span>${l}</span><b>${v}</b><small>${n || ''}</small></div>`;
const vline = (x, color, label) => ({ type: 'line', x0: x, x1: x, y0: 0, y1: 1, yref: 'paper', line: { color, width: 2, dash: label === 'base' ? 'dot' : 'solid' } });

function tabDist(r) {
  const d = r.distribution, o = r.options && !r.options.error ? r.options : null, m = r.market_price;
  const q = d.quantiles;
  const cards = [
    qualityBanner(r),
    card('Market price', usd(m), r.price_source),
    card('DCF belief median', usd(q.p50), `5–95%: ${usd(q.p5)} to ${usd(q.p95)}`),
    card('Base case', usd(d.base_case), 'every input at its base'),
    r.wacc && r.wacc.base ? card('WACC (base)', pc(r.wacc.base), 'CAPM from market data, see AUDIT') : '',
    card('Chance value ≥ market', pc(d.p_above_market), `market at the ${pc(d.market_percentile, 0)} percentile`),
    o ? card('Option-implied median', usd(o.option_quantiles.p50), `${o.expiry} (${o.days}d), ${o.strikes_used} strikes`) : '',
    o && o.combined.product ? card('Combined median', usd(o.combined.product.p50), `P(above market) ${pc(o.combined.product.p_above_market)}`) : '',
  ].join('');
  const tr = [];
  if (o) {
    const c = o.chart;
    tr.push({ x: c.grid, y: c.dcf, name: 'DCF beliefs', line: { color: '#8a93a3', width: 2 } });
    tr.push({ x: c.grid, y: c.option, name: 'Option market', line: { color: '#3498db', width: 2 } });
    tr.push({ x: c.grid, y: c.mixture, name: 'Mixture 50/50', line: { color: '#9b59b6', width: 1.5, dash: 'dot' } });
    if (c.product) tr.push({ x: c.grid, y: c.product, name: 'Combined (product)', line: { color: '#f0a500', width: 3 } });
  } else tr.push({ x: d.grid, y: d.density, name: 'DCF beliefs', line: { color: '#f0a500', width: 2.5 }, fill: 'tozeroy' });
  const warn = o && o.combined.overlap < 1e-3 ? '<div class="eng-warn">The DCF beliefs and the option market barely overlap: they disagree strongly, so the product density is a diagnostic, not a forecast.</div>' : '';
  const opterr = r.options && r.options.error ? `<div class="eng-warn">Options unavailable: ${r.options.error}</div>` : '';
  const rows = ['p5', 'p25', 'p50', 'p75', 'p95'].map(k => `<tr><td>${k}</td><td>${usd(q[k])}</td>${o ? `<td>${usd(o.combined.option_alone[k] ?? o.option_quantiles[k])}</td><td>${o.combined.product ? usd(o.combined.product[k]) : '—'}</td>` : ''}</tr>`).join('');
  $('eng-body').innerHTML = `<div class="eng-cards">${cards}</div>${warn}${opterr}<div id="eng-p1" class="eng-plot"></div>
    <table class="eng-t"><tr><th></th><th>DCF beliefs</th>${o ? '<th>Option market</th><th>Combined</th>' : ''}</tr>${rows}</table>
    <div class="eng-pre" style="margin-top:6px">${d.correlated ? 'Drivers are correlated (Gaussian copula).' : 'Drivers are independent.'} Price sd ${usd(d.sd)}${d.sd_independent ? `, ${usd(d.sd_independent)} if independent` : ''}. Feasible range ${usd(d.feasible_interval[0])} to ${usd(d.feasible_interval[1])}. ${o ? o.note : ''}</div>`;
  Plotly.newPlot('eng-p1', tr, { ...PL, xaxis: { title: 'fair value per share ($)' }, yaxis: { title: 'density', showticklabels: false },
    shapes: [vline(m, '#e74c3c', 'market'), vline(d.base_case, '#2ecc71', 'base')], legend: { orientation: 'h', y: 1.12 },
    annotations: [{ x: m, y: 1, yref: 'paper', text: 'market', showarrow: false, font: { color: '#e74c3c' } }, { x: d.base_case, y: 0.93, yref: 'paper', text: 'base', showarrow: false, font: { color: '#2ecc71' } }] }, { responsive: true });
}

function tabPoly(r) {
  const p = r.polytope, m = r.market_price, mesh = p.mesh, dr = p.draws, b = p.bounds;
  const [nx, ny, nz] = p.outputs;
  const traces = [
    { type: 'mesh3d', x: mesh.x, y: mesh.y, z: mesh.z, i: mesh.i, j: mesh.j, k: mesh.k, opacity: 0.22, color: '#f0a500', name: 'feasible polytope', flatshading: true },
    { type: 'scatter3d', mode: 'markers', x: dr.x, y: dr.y, z: dr.z, marker: { size: 1.6, color: dr.x, colorscale: 'Viridis', opacity: 0.55 }, name: 'belief draws' },
    { type: 'scatter3d', mode: 'markers', x: mesh.x, y: mesh.y, z: mesh.z, marker: { size: 3.5, color: '#f0a500' }, name: 'vertices' },
  ];
  const y0 = b[ny][0], y1 = b[ny][1], z0 = b[nz][0], z1 = b[nz][1];
  traces.push({ type: 'mesh3d', x: [m, m, m, m], y: [y0, y1, y1, y0], z: [z0, z0, z1, z1], i: [0, 0], j: [1, 2], k: [2, 3], opacity: 0.3, color: '#e74c3c', name: 'market price' });
  const t = r.tornado;
  const tor = t.rows.slice().reverse();
  const roles = Object.entries(p.roles || {}).reduce((a, [k, v]) => { (a[v] = a[v] || []).push(k); return a; }, {});
  $('eng-body').innerHTML = `<div id="eng-p2" class="eng-plot" style="height:520px"></div>
    <div class="eng-pre">${p.vertices} vertices, ${p.facets} facets. Axes: ${p.outputs.join(', ')}. The amber body is every combination of outputs the inputs can produce; the dots are belief-weighted draws (dense where beliefs concentrate); the red plane is today's market price on the price axis. Where the plane misses the dots, the market price sits outside what the beliefs consider likely.</div>
    <div id="eng-p3" class="eng-plot" style="height:360px;margin-top:8px"></div>
    <div class="eng-pre">${(p.hull_lines || []).join('\n')}</div>
    <div class="eng-pre">${Object.entries(roles).map(([k, v]) => `${k} inputs (${v.length}): ${v.slice(0, 8).join(', ')}${v.length > 8 ? ' …' : ''}`).join('\n')}</div>`;
  Plotly.newPlot('eng-p2', traces, { ...PL, margin: { t: 10, r: 0, b: 0, l: 0 }, scene: { xaxis: { title: nx }, yaxis: { title: ny }, zaxis: { title: nz }, bgcolor: '#0b0f15' }, legend: { orientation: 'h' } }, { responsive: true });
  Plotly.newPlot('eng-p3', [
    { type: 'bar', orientation: 'h', y: tor.map(x => x.name), x: tor.map(x => x.low_value - t.centre), name: 'input at low', marker: { color: '#3498db' } },
    { type: 'bar', orientation: 'h', y: tor.map(x => x.name), x: tor.map(x => x.high_value - t.centre), name: 'input at high', marker: { color: '#f0a500' } }],
    { ...PL, barmode: 'relative', margin: { t: 24, r: 14, b: 40, l: 130 }, title: { text: `What moves the price (others at base ${usd(t.centre)})`, font: { size: 11 } }, xaxis: { title: 'change in price ($)' } }, { responsive: true });
}
function tabReverse(r) {
  const v = r.reverse, s = v.story;
  const imp = v.implied.map(x => `<tr><td>${x.name}</td><td>${fmtVal(x.belief_mean)}</td><td>${fmtVal(x.implied_mean)}</td><td>${fmtVal(x.p10)} to ${fmtVal(x.p90)}</td><td>${x.shift_sd >= 0 ? '+' : ''}${num(x.shift_sd)}</td></tr>`).join('');
  const mv = s && s.moves ? s.moves.slice().reverse() : [];
  $('eng-body').innerHTML = `<div class="eng-pre">${v.lines.slice(0, 3).join('\n')}</div>
    <h4 style="margin:8px 0 2px;color:var(--accent)">Cheapest story that justifies today's price</h4>
    <div class="eng-pre">${s ? s.lines.join('\n') : 'not computed'}</div>
    ${mv.length ? '<div id="eng-p4" class="eng-plot" style="height:300px"></div>' : ''}
    <h4 style="margin:8px 0 2px;color:var(--accent)">What each input must be if only it moves (kernel-weighted among draws near the market price)</h4>
    <table class="eng-t"><tr><th>input</th><th>belief mean</th><th>implied</th><th>p10 to p90</th><th>shift (belief sd)</th></tr>${imp}</table>`;
  if (mv.length) Plotly.newPlot('eng-p4', [{ type: 'bar', orientation: 'h', y: mv.map(x => x.name), x: mv.map(x => x.half_widths), marker: { color: mv.map(x => x.half_widths >= 0 ? '#f0a500' : '#3498db') } }],
    { ...PL, margin: { t: 20, r: 14, b: 40, l: 130 }, xaxis: { title: 'move, in half-widths of the input range (±1 = edge of range)' } }, { responsive: true });
}

function tabOptions(r) {
  const o = r.options;
  if (!o || o.error) { $('eng-body').innerHTML = `<div class="eng-warn">${o ? 'Options unavailable: ' + o.error : 'Options were switched off for this run.'}</div>`; return; }
  const g = o.atm_greeks, em = o.expected_move;
  const gr = g ? ['delta', 'gamma', 'theta', 'vega', 'rho'].map(k => `<tr><td>${k}</td><td>${num(g.call[k], 4)}</td><td>${num(g.put[k], 4)}</td></tr>`).join('') : '';
  const c = o.combined;
  const sum = [['DCF beliefs', c.dcf_alone], ['Option market', c.option_alone], ['Combined', c.product], ['Mixture 50/50', c.mixture]].map(([n, x]) =>
    `<tr><td>${n}</td>${x ? `<td>${usd(x.p5)}</td><td>${usd(x.p50)}</td><td>${usd(x.p95)}</td><td>${pc(x.p_above_market)}</td>` : '<td colspan="4">no overlap</td>'}</tr>`).join('');
  $('eng-body').innerHTML = `<div class="eng-cards">${card('Spot', usd(o.spot), `expiry ${o.expiry}, ${o.days} days`)}${card('Risk-free', pc(o.rate, 2), '')}
    ${card('ATM implied vol', o.atm ? pc(o.atm.iv) : '—', o.atm ? 'strike ' + num(o.atm.strike, 0) : '')}${em ? card('Expected move', '±' + usd(em.dollars), '±' + pc(em.pct) + ' to expiry') : ''}
    ${card('Smile fit error', num(o.fit_error_vol_points) + ' vol pts', o.strikes_used + ' strikes')}</div>
    <div id="eng-p5" class="eng-plot" style="height:300px"></div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px">
      <div><h4 style="margin:8px 0 2px;color:var(--accent)">ATM Greeks (Black-Scholes at the fitted vol)</h4><table class="eng-t"><tr><th></th><th>call</th><th>put</th></tr>${gr}</table></div>
      <div><h4 style="margin:8px 0 2px;color:var(--accent)">Price at expiry, mapped to today</h4><table class="eng-t"><tr><th></th><th>p5</th><th>p50</th><th>p95</th><th>P(above spot)</th></tr>${sum}</table></div></div>
    <div class="eng-pre" style="margin-top:6px">${o.note} Forward ${usd(o.forward)}; option-implied mean ${usd(o.option_mean)}.</div>`;
  Plotly.newPlot('eng-p5', [{ x: o.smile.map(s => s.strike), y: o.smile.map(s => s.iv), mode: 'markers+lines', name: 'implied vol', line: { color: '#3498db' } }],
    { ...PL, xaxis: { title: 'strike' }, yaxis: { title: 'implied vol', tickformat: '.0%' }, shapes: [{ type: 'line', x0: o.spot, x1: o.spot, y0: 0, y1: 1, yref: 'paper', line: { color: '#e74c3c' } }] }, { responsive: true });
}

function qualityBanner(r) {
  const q = r.quality || []; if (!q.length) return '';
  const F = (window.SIGLIB && window.SIGLIB.FLAG) || {};
  const items = q.map(k => { const [lvl, txt] = F[k] || ['info', k]; return `<li><b>${k.replace(/_/g, ' ')}</b> (${lvl}): ${txt}</li>`; }).join('');
  const bad = q.some(k => (F[k] || [])[0] !== 'info');
  return `<div class="eng-pre" role="note" style="border-left:3px solid ${bad ? 'var(--red)' : 'var(--border-hi)'};margin-bottom:8px">Data-quality flags for this company:<ul style="margin:4px 0 0 18px">${items}</ul></div>`;
}
function auditExtra(r) {
  const w = r.wacc || {}, parts = Object.entries(w.parts || {});
  const rows = parts.map(([k, v]) => `<tr><td>${k}</td><td>${num(v.low, 4)}</td><td>${num(v.base, 4)}</td><td>${num(v.high, 4)}</td><td style="text-align:left">${v.source}</td></tr>`).join('');
  return `${qualityBanner(r)}<h4 style="margin:12px 0 4px;color:var(--accent)">Discount rate inputs${w.base ? ` (base WACC ${pc(w.base)})` : ''}</h4>
    ${rows ? `<table class="eng-t"><tr><th>input</th><th>low</th><th>base</th><th>high</th><th style="text-align:left">source</th></tr>${rows}</table>` : '<div class="eng-pre">Model defaults (no market data, or WACC entered directly).</div>'}
    <div class="eng-pre">${(w.notes || []).join(' ')}${r.industry ? ` Industry: ${r.industry}.` : ''}</div>`;
}
function tabAudit(r) {
  const a = r.audit, base = a.polytope_model.price;
  const row = (name, x, note) => {
    const price = x && x.price != null ? x.price : null;
    return `<tr><td>${name}</td><td>${price == null ? (x && x.error ? 'error' : '—') : usd(price)}</td><td>${price == null ? '' : (price / base - 1 >= 0 ? '+' : '') + pc(price / base - 1, 2)}</td><td style="text-align:left">${x && x.error ? x.error : note}</td></tr>`;
  };
  const e = a.erp_engine || {};
  const chk = Object.fromEntries((a.checks || []).map(c => [c.engine, c]));
  const stColor = { ok: 'var(--green)', fail: 'var(--red)', error: 'var(--red)', incomplete: 'var(--accent)' };
  const badge = (st) => st ? `<b style="color:${stColor[st] || 'var(--text-dim)'}">${st.toUpperCase()}</b>` : '';
  $('eng-body').innerHTML = `<div class="eng-pre">The same base-case assumptions valued three independent ways. Agreement to the cent means the implementations match; a gap of a few percent comes from conventions. Audit status: ${badge(a.status) || '—'}${(a.checks || []).map(c => ` · ${c.engine} ${badge(c.status)} (limit ${c.threshold_pct}%)`).join('')}</div>
    <div class="eng-pre">${esc(r.net_debt_note || '')}</div>
    <table class="eng-t"><tr><th>engine</th><th>price</th><th>vs polytope model</th><th style="text-align:left">note</th></tr>
    ${row('Polytope model (nd_geometry)', a.polytope_model, a.polytope_model.method)}
    ${row('Research platform engine (erp_engine)', e, e.price != null ? `EV $${num(e.enterprise_value, 0)}m, terminal share ${pc(e.terminal_share)}, engine ${e.engine_version}, input hash ${e.input_hash}` : '')}
    ${row('dcf_core', a.dcf_core, (a.dcf_core && a.dcf_core.method) || '')}</table>
    ${auditExtra(r)}
    <div class="eng-pre" style="margin-top:8px">${a.notes.join('\n')}\n\nCompany: revenue $${num(r.company.base_revenue_m, 0)}m, shares ${num(r.company.shares_m, 1)}m, net debt $${num(r.company.net_debt_m, 0)}m.\n${(r.notes || []).join('\n')}</div>`;
}

const TABS = [['dist', 'DISTRIBUTION', tabDist], ['poly', 'POLYTOPE', tabPoly], ['rev', 'REVERSE DCF', tabReverse], ['opt', 'OPTIONS', tabOptions], ['audit', 'AUDIT', tabAudit]];

function renderResult() {
  const r = S.result; if (!r) return;
  $('eng-tabs').innerHTML = TABS.map(([k, label]) => `<button type="button" role="tab" aria-selected="${S.tab === k}" class="eng-tab ${S.tab === k ? 'on' : ''}" data-k="${k}">${label}</button>`).join('');
  $('eng-tabs').querySelectorAll('.eng-tab').forEach(t => t.addEventListener('click', () => { S.tab = t.dataset.k; renderResult(); }));
  TABS.find(t => t[0] === S.tab)[2](r);
}

function init() {
  const root = $('engine-root'); if (!root) return;
  root.innerHTML = `<div class="eng">
    <div class="eng-bar">
      <label>Ticker<input type="text" id="eng-ticker" value="NFLX"></label>
      <label>Years<input type="number" id="eng-years" value="10" min="1" max="10"></label>
      <label>Draws<input type="number" id="eng-draws" value="4000" step="500"></label>
      <label>Range width ×<input type="number" id="eng-width" value="1" step="0.25" min="0.25" max="6"></label>
      <label>Correlation<select id="eng-corr"><option value="prior">prior</option><option value="none">none</option><option value="historical">historical</option></select></label>
      <label>Price override<input type="text" id="eng-price" placeholder="live"></label>
      <label>Option expiry<input type="text" id="eng-expiry" placeholder="nearest"></label>
      <label class="eng-chk"><input type="checkbox" id="eng-wacc" checked>WACC from parts</label>
      <label class="eng-chk"><input type="checkbox" id="eng-peryear">per-year inputs</label>
      <label class="eng-chk"><input type="checkbox" id="eng-opt" checked>options</label>
      <button class="eng-btn" id="eng-load">LOAD ASSUMPTIONS</button><button class="eng-btn" id="eng-run">RUN VALUATION</button>
      <span class="eng-status" id="eng-status"></span></div>
    <div class="eng-main"><div class="eng-assume" id="eng-assume"></div>
      <div class="eng-out"><div class="eng-tabs" id="eng-tabs"></div><div id="eng-body"><div class="eng-pre">Load a ticker, edit the assumptions you disagree with, then run. The valuation produces a probability density for fair value, the polytope of every combination the assumptions allow, what today's price implies, the option market's own density, and a cross-check against two other valuation engines.</div></div></div></div></div>`;
  $('eng-load').addEventListener('click', loadDefaults); $('eng-run').addEventListener('click', runEngine);
  // Shared ticker (#27): start from the ticker used elsewhere, and share this one when it is loaded.
  if (window.currentTicker) $('eng-ticker').value = window.currentTicker;
  $('eng-load').addEventListener('click', () => window.setTicker && window.setTicker($('eng-ticker').value));
  $('eng-run').addEventListener('click', () => window.setTicker && window.setTicker($('eng-ticker').value));
  $('eng-ticker').addEventListener('keydown', e => { if (e.key === 'Enter') loadDefaults(); });
  ['eng-wacc', 'eng-peryear', 'eng-years'].forEach(id => $(id).addEventListener('change', () => { if (S.defaults) loadDefaults(); }));
  renderAssumptions();
}
document.addEventListener('DOMContentLoaded', init);
if (document.readyState !== 'loading') init();
})();