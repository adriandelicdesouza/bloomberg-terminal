// Confluence signals page (loaded after signals.js).
(() => {
const { S, FAM, score, zcell, badge, f2, api, VC, $ } = window.SIGLIB;
function shell() {
  const root = $('sig-root'); if (!root) return;
  const wl = (() => { try { return localStorage.getItem('sig-wl') || ''; } catch (e) { return ''; } })();
  root.innerHTML = `<div class="sg">
    <div class="sg-bar"><label>Watchlist (comma separated)<input class="term-input" type="text" id="sg-wl" value="${wl}" placeholder="e.g. NFLX, GOOGL, UBER"></label>
      <label style="flex-direction:row;align-items:center;gap:6px"><input type="checkbox" id="sg-held" checked>include portfolio holdings</label>
      <label style="flex-direction:row;align-items:center;gap:6px"><input type="checkbox" id="sg-dcf" checked>run DCF (slow)</label>
      <button class="term-btn" id="sg-run">RUN SIGNALS</button><span class="sg-note" id="sg-status"></span></div>
    <div id="sg-out"></div></div>`;
  $('sg-run').onclick = run;
}
async function run() {
  if (S.busy) return; S.busy = true;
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
    stt.textContent = 'done ' + S.data.asof; draw();
  } catch (e) { stt.textContent = 'failed: ' + e.message; stt.style.color = 'var(--red)'; }
  S.busy = false;
}
async function init() {
  shell();
  try { S.data = await api('/latest'); $('sg-status').textContent = 'last run ' + S.data.asof; draw(); }
  catch (e) { $('sg-out').innerHTML = '<div class="sg-note" style="padding:20px">No signal run yet. Press RUN SIGNALS to score your holdings (and any watchlist names).</div>'; }
}
function draw() {
  const d = S.data; if (!d) return;
  const rows = d.rows.map(score);
  const key = { conviction: (r) => -Math.abs(r.conviction), score: (r) => -(r.score ?? -9), ticker: (r) => r.ticker, weight: (r) => -(r.weight || 0) }[S.sort];
  rows.sort((a, b) => { const x = key(a), y = key(b); return typeof x === 'string' ? x.localeCompare(y) : x - y; });
  const held = rows.filter((r) => r.weight), pw = held.reduce((a, r) => a + r.weight * (r.score || 0), 0);
  const nl = rows.filter((r) => r.verdict === 'LONG CANDIDATE').length, na = rows.filter((r) => r.verdict === 'AVOID / TRIM').length, nm = rows.filter((r) => r.mis).length;
  const kp = (l, v, c) => `<div class="summary-box"><div class="s-label">${l}</div><div class="s-value ${c || ''}" style="font-size:18px">${v}</div></div>`;
  const slider = (id, l, min, max, step, val, fmt, tip, attr) => `<div class="sg-sl"><span>${l}</span><input type="range" min="${min}" max="${max}" step="${step}" value="${val}" ${attr || `id="${id}"`}><b style="font-family:var(--mono)">${fmt}</b><small>${tip}</small></div>`;
  $('sg-out').innerHTML = `
  <div class="sg-kpis">${kp('Long candidates', nl, nl ? 'up' : '')}${kp('Avoid / trim', na, na ? 'down' : '')}${kp('Valid mispricings', nm)}${kp('Portfolio confluence', held.length ? f2(pw) : '—', pw > 0 ? 'up' : pw < 0 ? 'down' : '')}${kp('Names scored', rows.length)}</div>
  <div class="sg-grid">
    <div class="card"><div class="card-header"><span class="card-title">Assumptions</span></div>
      ${FAM.map(([k, l, tip]) => slider('', l, 0, 1, .05, S.w[k], S.w[k].toFixed(2), tip, `data-w="${k}"`)).join('')}
      ${slider('sg-widen', 'DCF sd widening', 1, 4, .25, S.widen, S.widen.toFixed(2) + 'x', 'backtests showed filing-based beliefs too narrow (80% band held ~42%)')}
      ${slider('sg-thr', 'Signal threshold', .25, 1.5, .05, S.thr, S.thr.toFixed(2), 'min |z| for a family to count as agreeing')}
      ${slider('sg-agree', 'Min families agree', 2, 5, 1, S.minAgree, S.minAgree, 'needed for a full LONG / AVOID verdict')}
    </div>
    <div class="card"><div class="card-header"><span class="card-title">DCF value z vs relative-value z (top-right = cheap on both)</span></div><div style="position:relative;height:340px"><canvas id="sg-sc"></canvas></div></div>
  </div>
  <div class="card" style="padding:0"><div style="overflow:auto;max-height:calc(100vh - 560px);min-height:260px"><table class="sg-t"><thead><tr>
    <th data-s="ticker">Ticker</th><th data-s="weight">Held</th><th>Price</th><th>DCF value</th><th>Gap</th>${FAM.map(([k, l]) => `<th>${l}</th>`).join('')}<th data-s="score">Score</th><th>Agree</th><th data-s="conviction">Verdict</th><th>Mispricing</th><th></th></tr></thead><tbody>
    ${rows.map((r) => { const gap = r.dcf ? r.dcf.mean / r.dcf.price - 1 : null; return `<tr><td style="color:var(--accent);font-weight:500" title="${r.name || ''}">${r.ticker}</td><td>${r.weight ? (r.weight * 100).toFixed(1) + '%' : ''}</td>
      <td>${r.price ? '$' + r.price.toFixed(2) : '—'}</td><td>${r.dcf ? '$' + r.dcf.mean.toFixed(0) : (r.dcf_error ? '<span title="' + r.dcf_error + '" style="color:var(--text-muted)">n/a</span>' : '—')}</td><td class="${gap > 0 ? 'up' : gap < 0 ? 'down' : ''}">${gap == null ? '—' : f2(gap * 100, 0) + '%'}</td>
      ${FAM.map(([k]) => zcell(r.fam[k])).join('')}<td style="font-family:var(--mono)">${f2(r.score)}</td><td>${r.agree}/${r.n}</td><td>${badge(r.verdict)}</td>
      <td>${r.mis ? `<span class="sg-b" style="background:rgba(245,184,61,.2);color:var(--accent)">${r.mis}</span>` : ''}</td><td><button class="term-btn" style="padding:3px 10px;font-size:9px" data-open="${r.ticker}">DCF</button></td></tr>`; }).join('')}
    </tbody></table></div></div>
  <div class="card"><div class="card-header"><span class="card-title">Regression diagnostics (cross-section of ${d.universe_n} names)</span></div>
    ${Object.values(d.diag).map((g) => `<div class="sg-note" style="margin-bottom:8px"><b style="color:var(--text)">${g.label}</b>: n=${g.n}${g.r2 != null ? `, R²=${g.r2.toFixed(2)}, adj R²=${g.adj_r2.toFixed(2)}, residual sd=${g.resid_sd.toFixed(2)} log pts` : ''} · <b style="color:${g.valid ? 'var(--green)' : 'var(--red)'}">${g.valid ? 'model used' : 'too weak, ignored'}</b>${g.coef ? '<br>standardised coefficients: ' + Object.entries(g.coef).map(([k, v]) => `${k} ${f2(v)}${g.t[k] != null ? ' (t ' + f2(g.t[k], 1) + ')' : ''}`).join(' · ') : ''}</div>`).join('')}
    <div class="sg-note">${d.note} Signals are statistical screens, not forecasts: a "mispricing" flag needs the DCF and the regression to agree at |z| ≥ 1 while momentum does not strongly disagree. Out-of-sample edge is unproven; size positions with the Portfolio STATS tab.</div></div>`;
  document.querySelectorAll('[data-w]').forEach((i) => i.onchange = () => { S.w[i.dataset.w] = +i.value; draw(); });
  [['sg-widen', 'widen'], ['sg-thr', 'thr'], ['sg-agree', 'minAgree']].forEach(([id, k]) => { $(id).onchange = (e) => { S[k] = +e.target.value; draw(); }; });
  document.querySelectorAll('.sg-t th[data-s]').forEach((th) => th.onclick = () => { S.sort = th.dataset.s; draw(); });
  document.querySelectorAll('[data-open]').forEach((b) => b.onclick = () => { window.dcfView('engine'); $('eng-ticker').value = b.dataset.open; $('eng-load').click(); });
  if (S.chart) S.chart.destroy();
  const pts = rows.filter((r) => r.fam.relative != null && r.fam.valuation != null);
  const lab = { id: 'lab', afterDatasetsDraw(c) { const x = c.ctx; x.fillStyle = '#8190a5'; x.font = '10px IBM Plex Mono'; c.getDatasetMeta(0).data.forEach((p, i) => x.fillText(pts[i].ticker, p.x + 7, p.y + 3)); } };
  const ax = (t) => ({ min: -3.2, max: 3.2, title: { display: true, text: t, color: '#8190a5' }, ticks: { color: '#8190a5' }, grid: { color: '#1c2430' } });
  S.chart = new Chart($('sg-sc'), { type: 'scatter', plugins: [lab], data: { datasets: [{ data: pts.map((r) => ({ x: r.fam.valuation, y: r.fam.relative })), pointRadius: pts.map((r) => 4 + Math.min(Math.abs(r.score || 0), 2) * 3),
      backgroundColor: pts.map((r) => `rgba(${VC[r.verdict]},.75)`), borderWidth: 0 }] },
    options: { responsive: true, maintainAspectRatio: false, animation: false, plugins: { legend: { display: false }, tooltip: { callbacks: { label: (c) => `${pts[c.dataIndex].ticker}: val ${f2(c.parsed.x)}, rel ${f2(c.parsed.y)}` } } },
      scales: { x: ax('DCF value z (cheap →)'), y: ax('relative value z (cheap →)') } } });
}
init();
})();
