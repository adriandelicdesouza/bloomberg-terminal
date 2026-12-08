// Confluence signals page (loaded after signals.js).
(() => {
const { S, FAM, zcell, flags, badge, f2, esc, api, VC, $ } = window.SIGLIB;
const pct = (x, d = 0) => x == null || !isFinite(x) ? '—' : (x > 0 ? '+' : '') + (x * 100).toFixed(d) + '%';
function shell() {
  const root = $('sig-root'); if (!root) return;
  const wl = (() => { try { return localStorage.getItem('sig-wl') || ''; } catch (e) { return ''; } })();
  root.innerHTML = `<div class="sg">
    <div class="sg-bar" role="search" aria-label="Signal run settings">
      <label for="sg-wl">Watchlist (comma separated)<input class="term-input" type="text" id="sg-wl" value="${esc(wl)}" placeholder="e.g. NFLX, GOOGL, UBER" autocomplete="off" spellcheck="false"></label>
      <label class="sg-inline"><input type="checkbox" id="sg-held" checked>include portfolio holdings</label>
      <label class="sg-inline"><input type="checkbox" id="sg-dcf" checked>run DCF (slow, about 30 s per new name)</label>
      <button class="term-btn" id="sg-run" type="button">RUN SIGNALS</button>
      <button class="term-btn" id="sg-csv" type="button" disabled title="Download the scored table as CSV">EXPORT CSV</button>
      <span class="sg-note" id="sg-status" role="status" aria-live="polite"></span></div>
    <div id="sg-out"></div></div>`;
  $('sg-run').onclick = run;
  $('sg-csv').onclick = csv;
  $('sg-wl').addEventListener('keydown', (e) => { if (e.key === 'Enter') run(); });
}
async function run() {
  if (S.busy) return; S.busy = true;
  const btn = $('sg-run'); btn.disabled = true; btn.setAttribute('aria-busy', 'true');
  const wl = $('sg-wl').value; try { localStorage.setItem('sig-wl', wl); } catch (e) {}
  const stt = $('sg-status'); stt.style.color = ''; stt.textContent = 'starting…';
  try {
    const { job } = await api('/jobs', { method: 'POST', body: JSON.stringify({ tickers: wl.split(/[ ,]+/).filter(Boolean), include_holdings: $('sg-held').checked, run_dcf: $('sg-dcf').checked }) });
    for (;;) {
      const j = await api('/jobs/' + job);
      if (j.status === 'error') throw new Error(j.error);
      stt.textContent = `${j.stage} ${Math.round((j.progress || 0) * 100)}%`;
      if (j.status === 'done') { S.data = j.result; break; }
      await new Promise((r) => setTimeout(r, 2000));
    }
    stt.textContent = 'done ' + S.data.asof; await rescore();
  } catch (e) { stt.textContent = 'failed: ' + e.message; stt.style.color = 'var(--red)'; }
  S.busy = false; btn.disabled = false; btn.removeAttribute('aria-busy');
}
async function init() {
  shell();
  try {
    S.data = await api('/latest');
    const stale = S.data.model_version == null;
    $('sg-status').textContent = 'last run ' + S.data.asof + (stale ? ' (older engine: press RUN SIGNALS to recompute DCFs)' : '');
    await rescore();
  } catch (e) { $('sg-out').innerHTML = '<div class="sg-note" style="padding:20px">No signal run yet. Press RUN SIGNALS to score your holdings (and any watchlist names).</div>'; }
}
// Ask the server to score the latest run with the current slider settings.
async function rescore() {
  try {
    S.data = await api('/rescore', { method: 'POST', body: JSON.stringify({ weights: S.w, widen: S.widen, thr: S.thr, min_agree: S.minAgree, center: S.center }) });
  } catch (e) { $('sg-status').textContent = 'scoring failed: ' + e.message; $('sg-status').style.color = 'var(--red)'; }
  draw();
}
function rowsScored() {
  const rows = [...S.data.rows];
  const key = { conviction: (r) => -Math.abs(r.conviction), score: (r) => -(r.score ?? -9), ticker: (r) => r.ticker, weight: (r) => -(r.weight || 0),
    gap: (r) => -(r.dcf ? r.dcf.mean / r.dcf.price - 1 : -9) }[S.sort] || ((r) => 0);
  rows.sort((a, b) => { const x = key(a), y = key(b); return S.dir * (typeof x === 'string' ? x.localeCompare(y) : x - y); });
  return rows;
}
function csv() {
  if (!S.data) return;
  const head = ['ticker', 'name', 'held_weight', 'price', 'dcf_mean', 'dcf_base', 'dcf_gap', 'wacc', ...FAM.map(([k]) => k + '_z'), 'score', 'agree', 'verdict', 'mispricing', 'dcf_flags', 'dcf_error'];
  const q = (v) => v == null ? '' : /[",\n]/.test(String(v)) ? '"' + String(v).replace(/"/g, '""') + '"' : String(v);
  const lines = rowsScored().map((r) => [r.ticker, r.name, r.weight, r.price, r.dcf && r.dcf.mean, r.dcf && r.dcf.base, r.dcf ? r.dcf.mean / r.dcf.price - 1 : null,
    r.dcf && r.dcf.wacc, ...FAM.map(([k]) => r.fam[k]), r.score, `${r.agree}/${r.n}`, r.verdict, r.mis, ((r.dcf && r.dcf.quality) || []).join(' '), r.dcf_error].map(q).join(','));
  const blob = new Blob([[head.join(','), ...lines].join('\n')], { type: 'text/csv' });
  const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = `signals_${S.data.asof.replace(/[: ]/g, '-')}.csv`; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
function draw() {
  const d = S.data; if (!d) return;
  $('sg-csv').disabled = false;
  const rows = rowsScored();
  const sm = d.summary || {}, pw = sm.portfolio_confluence;
  const nl = sm.long_candidates ?? 0, na = sm.avoid ?? 0, nm = sm.mispricings ?? 0;
  const bias = d.dcf_bias;
  const kp = (l, v, c, tip) => `<div class="summary-box"${tip ? ` title="${esc(tip)}"` : ''}><div class="s-label">${l}</div><div class="s-value ${c || ''}" style="font-size:18px">${v}</div></div>`;
  const slider = (id, l, min, max, step, val, fmt, tip, attr) => `<div class="sg-sl"><label for="${id}">${l}</label><input type="range" min="${min}" max="${max}" step="${step}" value="${val}" id="${id}" ${attr || ''} aria-describedby="${id}-h"><b style="font-family:var(--mono)" aria-hidden="true">${fmt}</b><small id="${id}-h">${tip}</small></div>`;
  const sortTh = (k, l, tip) => `<th${S.sort === k ? ` aria-sort="${S.dir > 0 ? 'descending' : 'ascending'}"` : ''}><button type="button" data-s="${k}"${tip ? ` title="${esc(tip)}"` : ''}>${l}${S.sort === k ? (S.dir > 0 ? ' ▾' : ' ▴') : ''}</button></th>`;
  const th = (l, tip) => `<th><span${tip ? ` title="${esc(tip)}"` : ''}>${l}</span></th>`;
  $('sg-out').innerHTML = `
  <div class="sg-kpis">${kp('Long candidates', nl, nl ? 'up' : '')}${kp('Avoid / trim', na, na ? 'down' : '')}${kp('Valid mispricings', nm)}${kp('Portfolio confluence', pw == null ? '—' : f2(pw), pw > 0 ? 'up' : pw < 0 ? 'down' : '', 'sum of market weight x score over held names')}${kp('Names scored', rows.length)}
    ${kp('DCF vs market, median', bias == null ? '—' : pct(Math.exp(bias) - 1), bias < 0 ? 'down' : 'up', `Median of DCF mean / price - 1 over ${d.dcf_bias_n || 0} usable DCFs. A large negative number means the model (2% terminal growth, CAPM discount rate) is harsher than the market on almost every name; tick "centre on the median gap" to rank names against each other instead.`)}</div>
  <div class="sg-grid">
    <div class="card"><div class="card-header"><span class="card-title">Assumptions</span></div>
      ${FAM.map(([k, l, tip]) => slider('sg-w-' + k, l, 0, 1, .05, S.w[k], S.w[k].toFixed(2), tip, `data-w="${k}"`)).join('')}
      ${slider('sg-widen', 'DCF sd widening', 1, 4, .25, S.widen, S.widen.toFixed(2) + 'x', 'hand-set: filing-based belief bands look too narrow; not validated by a backtest (see docs/SIGNALS.md)')}
      ${slider('sg-thr', 'Signal threshold', .25, 1.5, .05, S.thr, S.thr.toFixed(2), 'min |z| for a family to count as agreeing')}
      ${slider('sg-agree', 'Min families agree', 2, 5, 1, S.minAgree, S.minAgree, 'needed for a full LONG / AVOID verdict')}
      <label class="sg-inline" style="display:flex;gap:6px;align-items:center;margin-top:8px;font-size:12px"><input type="checkbox" id="sg-center" ${S.center ? 'checked' : ''} ${bias == null ? 'disabled' : ''}>
        Centre DCF scores on the median gap (${bias == null ? 'needs 5+ DCFs' : pct(Math.exp(bias) - 1)})</label>
      <small class="sg-note" style="display:block;margin-top:2px">Off: absolute value vs price. On: cheap or rich relative to the other names, removing the model's market-wide bias.</small>
    </div>
    <div class="card"><div class="card-header"><span class="card-title" id="sg-sc-t">DCF value z vs relative-value z (top-right = cheap on both)</span></div><div style="position:relative;height:340px"><canvas id="sg-sc" role="img" aria-labelledby="sg-sc-t"></canvas></div></div>
  </div>
  <div class="card" style="padding:0"><div style="overflow:auto;max-height:calc(100vh - 560px);min-height:260px"><table class="sg-t"><caption class="sr-only">Confluence signals by ticker. Column headers with buttons sort the table.</caption><thead><tr>
    ${sortTh('ticker', 'Ticker')}${sortTh('weight', 'Held')}${th('Price')}${th('DCF value', 'belief-weighted mean; hover for the base case')}${sortTh('gap', 'Gap', 'DCF mean / price - 1')}${th('WACC')}${FAM.map(([k, l, tip]) => th(l, tip)).join('')}${sortTh('score', 'Score')}${th('Agree')}${sortTh('conviction', 'Verdict')}${th('Mispricing')}${th('<span class="sr-only">Actions</span>')}</tr></thead><tbody>
    ${rows.map((r) => { const dc = r.dcf, gap = dc ? dc.mean / dc.price - 1 : null, ex = dc && (dc.excluded || []).length;
      const dcfCell = dc ? `<span title="base case $${dc.base.toFixed(2)}; market percentile ${(dc.pct * 100).toFixed(0)}%"${ex ? ' style="color:var(--text-dim);text-decoration:line-through"' : ''}>$${dc.mean.toFixed(dc.mean < 100 ? 2 : 0)}</span>`
        : (r.dcf_error ? `<span title="${esc(r.dcf_error)}" style="color:var(--text-dim)">n/a</span>` : '—');
      return `<tr><td><span style="color:var(--accent);font-weight:500" title="${esc(r.name || '')}">${esc(r.ticker)}</span>${flags(r)}</td><td>${r.weight ? (r.weight * 100).toFixed(1) + '%' : r.held ? '<span title="No live price, so no market weight" style="color:var(--text-dim)">n/a</span>' : ''}</td>
      <td>${r.price ? '$' + r.price.toFixed(2) : '—'}</td><td>${dcfCell}</td><td class="${ex ? '' : gap > 0 ? 'up' : gap < 0 ? 'down' : ''}">${gap == null ? '—' : pct(gap)}</td>
      <td>${dc && dc.wacc ? (dc.wacc * 100).toFixed(1) + '%' : '—'}</td>
      ${FAM.map(([k]) => zcell(r.fam[k])).join('')}<td style="font-family:var(--mono)">${f2(r.score)}</td><td>${r.agree}/${r.n}</td><td>${badge(r.verdict)}</td>
      <td>${r.mis ? `<span class="sg-b" style="background:rgba(245,184,61,.2);color:var(--accent)">${r.mis}</span>` : ''}</td><td><button class="term-btn" type="button" style="padding:3px 10px;font-size:10.5px" data-open="${esc(r.ticker)}" aria-label="Open ${esc(r.ticker)} in the valuation engine">DCF</button></td></tr>`; }).join('')}
    </tbody></table></div></div>
  <div class="card"><div class="card-header"><span class="card-title">Regression diagnostics (cross-section of ${d.universe_n} names)</span></div>
    ${Object.values(d.diag).map((g) => `<div class="sg-note" style="margin-bottom:8px"><b style="color:var(--text)">${g.label}</b>: n=${g.n}${g.r2 != null ? `, R²=${g.r2.toFixed(2)}, adj R²=${g.adj_r2.toFixed(2)}, residual sd=${g.resid_sd.toFixed(2)} log pts` : ''} · <b style="color:${g.valid ? 'var(--green)' : 'var(--red)'}">${g.valid ? 'model used' : 'too weak, ignored'}</b>${g.coef ? '<br>standardised coefficients: ' + Object.entries(g.coef).map(([k, v]) => `${k} ${f2(v)}${g.t[k] != null ? ' (t ' + f2(g.t[k], 1) + ')' : ''}`).join(' · ') : ''}</div>`).join('')}
    <div class="sg-note">${esc(d.note)} Flags next to a ticker: red = DCF left out, amber = half weight, grey = information; hover for the reason. Signals are statistical screens, not forecasts, and their calibration is not backtested here: a "mispricing" flag needs the DCF and the regression to agree at |z| ≥ 1 while momentum does not strongly disagree. Out-of-sample edge is unproven; size positions with the Portfolio STATS tab.</div></div>`;
  document.querySelectorAll('[data-w]').forEach((i) => i.oninput = () => { S.w[i.dataset.w] = +i.value; i.nextElementSibling.textContent = (+i.value).toFixed(2); });
  document.querySelectorAll('[data-w]').forEach((i) => i.onchange = () => rescore());
  [['sg-widen', 'widen'], ['sg-thr', 'thr'], ['sg-agree', 'minAgree']].forEach(([id, k]) => { $(id).onchange = (e) => { S[k] = +e.target.value; rescore(); }; });
  $('sg-center').onchange = (e) => { S.center = e.target.checked; try { localStorage.setItem('sig-center', S.center ? '1' : '0'); } catch (x) {} rescore(); };
  document.querySelectorAll('.sg-t th button[data-s]').forEach((b) => b.onclick = () => { const k = b.dataset.s; S.dir = S.sort === k ? -S.dir : 1; S.sort = k; draw(); const nb = document.querySelector(`.sg-t th button[data-s="${k}"]`); if (nb) nb.focus(); });
  document.querySelectorAll('[data-open]').forEach((b) => b.onclick = () => { window.dcfView('engine'); $('eng-ticker').value = b.dataset.open; $('eng-load').click(); });
  if (S.chart) S.chart.destroy();
  const pts = rows.filter((r) => r.fam.relative != null && r.fam.valuation != null);
  const lab = { id: 'lab', afterDatasetsDraw(c) { const x = c.ctx; x.fillStyle = '#a3adbd'; x.font = '11px IBM Plex Mono'; c.getDatasetMeta(0).data.forEach((p, i) => x.fillText(pts[i].ticker, p.x + 7, p.y + 3)); } };
  const ax = (t) => ({ min: -3.2, max: 3.2, title: { display: true, text: t, color: '#a3adbd' }, ticks: { color: '#a3adbd' }, grid: { color: '#1c2430' } });
  S.chart = new Chart($('sg-sc'), { type: 'scatter', plugins: [lab], data: { datasets: [{ data: pts.map((r) => ({ x: r.fam.valuation, y: r.fam.relative })), pointRadius: pts.map((r) => 4 + Math.min(Math.abs(r.score || 0), 2) * 3),
      backgroundColor: pts.map((r) => `rgba(${VC[r.verdict]},.75)`), borderWidth: 0 }] },
    options: { responsive: true, maintainAspectRatio: false, animation: false, plugins: { legend: { display: false }, tooltip: { callbacks: { label: (c) => `${pts[c.dataIndex].ticker}: val ${f2(c.parsed.x)}, rel ${f2(c.parsed.y)}` } } },
      scales: { x: ax(S.center ? 'DCF value z, centred (cheap →)' : 'DCF value z (cheap →)'), y: ax('relative value z (cheap →)') } } });
}
init();
})();
