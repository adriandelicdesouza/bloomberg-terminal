// Portfolio tool v2: holdings, trades and checks tabs (loaded after portfolio.js).
(() => {
const { S, $, usd, pc, num, cls, sgn, api, kpi } = window.PF;
const COLS = [
  ['ticker', 'Ticker'], ['group', 'Coverage group'], ['industry', 'Industry'], ['weight', '% Port'], ['shares', 'Shares'], ['avg_cost', 'Avg cost'],
  ['price', 'Price'], ['ret', 'Return'], ['mv', 'MV'], ['own_per_b', 'Own/B'], ['cost', 'Cost basis'], ['cost_pct', 'Cost %'],
  ['street_target', 'Street tgt'], ['street_upside', 'Street up'], ['tfs_target', 'TFS tgt'], ['tfs_upside', 'TFS up'],
  ['realized', 'Realized'], ['unrealized', 'Unrealized'], ['total', 'Total']];
const toast = (m, bad) => { const e = $('pf-msg'); if (e) { e.textContent = m; e.className = 'pf-msg' + (bad ? ' pf-bad' : ''); } };

function hold() {
  const { holdings, groups } = S.ov;
  const f = S.filter.toUpperCase();
  let rows = holdings.filter((h) => !f || h.ticker.includes(f) || (h.group || '').toUpperCase().includes(f) || (h.industry || '').toUpperCase().includes(f));
  const { k, d } = S.sort;
  rows = rows.slice().sort((a, b) => {
    const x = a[k], y = b[k];
    if (x == null) return 1; if (y == null) return -1;
    return (typeof x === 'string' ? x.localeCompare(y) : x - y) * d;
  });
  const tot = (key) => rows.reduce((a, h) => a + (h[key] || 0), 0);
  const cell = (h, key) => {
    const v = h[key];
    switch (key) {
      case 'ticker': return `<td class="tk">${v}</td>`;
      case 'group': return `<td><select data-grp="${h.ticker}">${groups.map((g) => `<option ${g === v ? 'selected' : ''}>${g}</option>`).join('')}</select></td>`;
      case 'industry': return `<td style="color:var(--text-dim)">${v || '—'}</td>`;
      case 'weight': case 'cost_pct': return `<td>${pc(v, 2)}</td>`;
      case 'shares': return `<td>${num(v, v % 1 ? 2 : 0)}</td>`;
      case 'own_per_b': return `<td>${num(v, 1)}</td>`;
      case 'ret': case 'street_upside': case 'tfs_upside': return `<td class="${cls(v)}">${sgn(v, pc)}</td>`;
      case 'tfs_target': return `<td><input class="term-input" data-tfs="${h.ticker}" value="${v == null ? '' : v}" placeholder="—" style="text-transform:none"></td>`;
      case 'realized': case 'unrealized': case 'total': return `<td class="${cls(v)}">${sgn(v, (x) => usd(x))}</td>`;
      case 'price': return `<td>${usd(v)}${h.priced ? '' : ' <span class="pf-bad" title="no live price">*</span>'}</td>`;
      default: return `<td>${usd(v)}</td>`;
    }
  };
  $('pf-body').innerHTML = `<div id="pf-trade"></div>
  <div class="card" style="padding:0;display:flex;flex-direction:column;min-height:0">
    <div class="card-header" style="padding:12px 16px 0"><span class="card-title">Holdings (${rows.length})</span><button class="term-btn" id="pf-new">+ NEW TRADE</button>
      <input class="term-input" id="pf-filter" placeholder="filter ticker, group, industry" value="${S.filter}" style="max-width:240px;text-transform:none;font-size:11px;padding:5px 10px"></div>
    <div style="overflow:auto;max-height:calc(100vh - 210px)"><table class="pf-tbl"><thead><tr>${COLS.map(([key, l]) => `<th data-s="${key}">${l}${S.sort.k === key ? (S.sort.d > 0 ? ' ▲' : ' ▼') : ''}</th>`).join('')}<th>Trade</th></tr></thead>
    <tbody>${rows.map((h) => `<tr>${COLS.map(([key]) => cell(h, key)).join('')}<td style="white-space:nowrap"><button class="term-btn pf-b buy" data-trade="BUY:${h.ticker}">BUY</button> <button class="term-btn pf-b sell" data-trade="SELL:${h.ticker}">SELL</button></td></tr>`).join('')}</tbody>
    <tfoot><tr style="font-weight:600"><td>Total</td><td></td><td></td><td>${pc(tot('weight'), 1)}</td><td></td><td></td><td></td><td></td><td>${usd(tot('mv'))}</td><td></td><td>${usd(tot('cost'))}</td><td></td><td></td><td></td><td></td><td></td>
    <td class="${cls(tot('realized'))}">${usd(tot('realized'))}</td><td class="${cls(tot('unrealized'))}">${usd(tot('unrealized'))}</td><td class="${cls(tot('total'))}">${usd(tot('total'))}</td><td></td></tr></tfoot></table></div></div>
    <div class="pf-msg" id="pf-msg">Set a TFS target to see TFS upside. Street targets are analyst mean targets. Prices in USD (CAD listings converted).</div>`;
  $('pf-filter').oninput = (e) => { S.filter = e.target.value; const p = e.target.selectionStart; hold(); const el = $('pf-filter'); el.focus(); el.setSelectionRange(p, p); };
  document.querySelectorAll('#pf-body th[data-s]').forEach((th) => th.onclick = () => { const key = th.dataset.s; S.sort = { k: key, d: S.sort.k === key ? -S.sort.d : -1 }; hold(); });
  document.querySelectorAll('[data-tfs]').forEach((i) => i.onchange = async () => {
    try { await api('/targets/' + i.dataset.tfs, { method: 'PUT', body: JSON.stringify({ value: i.value.trim() === '' ? null : Number(i.value) }) }); await window.PF.load(); S.tab = 'hold'; } catch (e) { toast(e.message, true); }
  });
  $('pf-new').onclick = () => tradePanel('', 'BUY');
  document.querySelectorAll('[data-trade]').forEach((b2) => b2.onclick = () => { const [a, t] = b2.dataset.trade.split(':'); tradePanel(t, a); });
  document.querySelectorAll('[data-grp]').forEach((i) => i.onchange = async () => {
    await api('/groups/' + i.dataset.grp, { method: 'PUT', body: JSON.stringify({ value: i.value }) }); await window.PF.load(); S.tab = 'hold';
  });
}

function tradePanel(ticker, action) {
  const h = S.ov.holdings.find((x) => x.ticker === ticker), cash = S.ov.summary.cash, today = new Date().toISOString().slice(0, 10);
  const box = $('pf-trade'); if (!box) return;
  box.innerHTML = `<div class="card" style="border-color:var(--accent)"><div class="card-header"><span class="card-title">${action === 'BUY' ? 'Buy' : 'Sell'} ${ticker || 'new position'}</span><button class="term-btn pf-b" id="tp-x" style="background:var(--bg-3);color:var(--text)">CLOSE</button></div>
    <div class="pf-form">
      <label>Action<select class="term-input" id="tp-act" style="width:90px"><option ${action === 'BUY' ? 'selected' : ''}>BUY</option><option ${action === 'SELL' ? 'selected' : ''}>SELL</option></select></label>
      <label>Ticker<input class="term-input" id="tp-tk" value="${ticker}" ${ticker ? 'readonly' : ''} placeholder="AAPL" style="width:100px"></label>
      <label>Quantity<input class="term-input" id="tp-qty" type="number" min="0" step="any" style="width:100px"></label>
      <label>Fill price (blank = market)<input class="term-input" id="tp-px" type="number" min="0" step="any" placeholder="${h ? h.price.toFixed(2) : 'market'}" style="width:150px"></label>
      <label>Currency<select class="term-input" id="tp-ccy" style="width:110px" title="Currency of the fill price. Auto = the listing's currency (CAD for TSX names)."><option value="">auto</option><option>USD</option><option>CAD</option></select></label>
      <label>Date<input class="term-input" id="tp-date" type="date" value="${today}" style="width:140px;text-transform:none"></label>
      <button class="term-btn pf-b" id="tp-q" data-q="0.25" style="background:var(--bg-3);color:var(--text)">25%</button><button class="term-btn pf-b" data-q="0.5" style="background:var(--bg-3);color:var(--text)">50%</button><button class="term-btn pf-b" data-q="1" style="background:var(--bg-3);color:var(--text)">ALL</button>
      <button class="term-btn" id="tp-go">RECORD</button>
    </div>
    <div class="pf-msg" id="tp-est" style="margin-top:8px"></div></div>`;
  const est = () => {
    const q = Number($('tp-qty').value) || 0, px = Number($('tp-px').value) || (h ? h.price : 0), a = $('tp-act').value, n = q * px;
    const after = a === 'BUY' ? cash - n : cash + n;
    $('tp-est').innerHTML = px ? `${a === 'BUY' ? 'Cost' : 'Proceeds'} <b>${usd(n)}</b> · cash after <b class="${after < 0 ? 'pf-bad' : ''}">${usd(after)}</b>${h ? ` · shares after <b>${num(h.shares + (a === 'BUY' ? q : -q), 2)}</b>` : ''}${a === 'SELL' && h && q > h.shares ? ' <span class="pf-bad">more than held</span>' : ''}` : 'Enter a quantity; the price defaults to the latest market price.';
  };
  ['tp-qty', 'tp-px', 'tp-act'].forEach((id) => $(id).oninput = est); est();
  box.querySelectorAll('[data-q]').forEach((b2) => b2.onclick = () => { const base = $('tp-act').value === 'SELL' ? (h ? h.shares : 0) : (h ? h.shares : 0) || 0; $('tp-qty').value = +(base * Number(b2.dataset.q)).toFixed(4); est(); });
  $('tp-x').onclick = () => { box.innerHTML = ''; };
  $('tp-go').onclick = async () => {
    const px = $('tp-px').value;
    try {
      const r = await api('/trades', { method: 'POST', body: JSON.stringify({ date: $('tp-date').value, ticker: $('tp-tk').value, action: $('tp-act').value, quantity: Number($('tp-qty').value), fill_price: px ? Number(px) : null, currency: $('tp-ccy').value || null }) });
      await window.PF.load(); S.tab = 'hold'; window.PF.render(); toast(`Recorded ${r.trade.action} ${r.trade.quantity} ${r.trade.ticker} @ ${r.trade.currency === 'CAD' ? 'C$' + num(r.trade.fill_price, 2) + ' = ' + usd(r.trade.fill_price_usd) : usd(r.trade.fill_price)}${r.trade.price_source === 'market' ? ' (market close ' + r.trade.date + ')' : ''}`);
    } catch (e) { $('tp-est').innerHTML = `<span class="pf-bad">${e.message}</span>`; }
  };
  box.scrollIntoView({ block: 'nearest' }); $('tp-qty').focus();
}

async function trades() {
  $('pf-body').innerHTML = '<div class="loading" style="height:160px"><div class="spinner"></div>LOADING TRADES…</div>';
  const t = await api('/trades');
  const today = new Date().toISOString().slice(0, 10);
  const rows = t.rows.slice().reverse();
  $('pf-body').innerHTML = `
  <div class="card"><div class="card-header"><span class="card-title">Trade ledger</span></div>
    <div class="pf-msg" id="pf-msg">Record buys and sells from the HOLDINGS tab (BUY / SELL on a row, or + NEW TRADE for a new position).</div>
    <div class="pf-stat"><span>Cash <b>${usd(t.cash)}</b></span><span>Realized <b class="${cls(t.realized)}">${usd(t.realized)}</b></span><span>${rows.length} trades</span></div>
  </div>
  <div class="card" style="padding:0"><div style="overflow:auto;max-height:calc(100vh - 300px)"><table class="pf-tbl"><thead><tr>
    <th>ID</th><th>Date</th><th>Ticker</th><th>Action</th><th>Qty</th><th>Fill (USD)</th><th>Currency</th><th>Shares after</th><th>Cost basis after</th><th>Realized</th><th>Validation</th><th></th></tr></thead><tbody>
    ${rows.map((r) => `<tr><td style="color:var(--text-dim)">${r.id}</td><td style="text-align:left">${r.date}</td><td class="tk" style="text-align:left">${r.ticker}</td>
      <td class="${r.action === 'BUY' ? 'up' : 'down'}" style="text-align:left">${r.action}</td><td>${num(r.quantity, r.quantity % 1 ? 2 : 0)}</td><td title="${r.price_source === 'market' ? 'Market close on trade date' : 'Entered manually'}">${usd(r.fill_price)}${r.price_source === 'market' ? ' <span style="color:var(--text-dim)">mkt</span>' : ''}</td>
      <td>${r.currency_unconfirmed
        ? `<span class="pf-bad" title="Listed in ${r.listing_currency}; the fill currency was never recorded, so it is treated as USD">? </span><button class="term-btn pf-b" data-ccy="USD" data-tid="${r.id}" title="The fill price ${r.fill_price} was in USD">USD</button><button class="term-btn pf-b" data-ccy="CAD" data-tid="${r.id}" title="The fill price ${r.fill_price} was in CAD: convert at the trade-date rate">CAD</button>`
        : r.currency && r.currency !== 'USD' ? `${r.currency} ${num(r.fill_price_local, 2)} <span style="color:var(--text-dim)">@ ${num(r.fx_usd, 4)}</span>` : (r.currency || 'USD')}</td>
      <td>${num(r.shares_after, r.shares_after % 1 ? 2 : 0)}</td><td>${usd(r.cost_basis_after)}</td><td class="${cls(r.realized)}">${r.action === 'SELL' ? sgn(r.realized, (x) => usd(x)) : ''}</td>
      <td class="${r.validation === 'OK' ? 'up' : 'pf-bad'}">${r.validation}</td><td><button class="del-btn" data-del="${r.id}">DEL</button></td></tr>`).join('')}
    </tbody></table></div></div>`;
  document.querySelectorAll('[data-ccy]').forEach((b) => b.onclick = async () => {
    if (!confirm(`Record trade ${b.dataset.tid}'s fill price as ${b.dataset.ccy}?`)) return;
    try { await api('/trades/' + b.dataset.tid + '/currency', { method: 'PUT', body: JSON.stringify({ currency: b.dataset.ccy }) }); await window.PF.load(); S.tab = 'trades'; await trades(); toast(`Trade ${b.dataset.tid}: currency recorded as ${b.dataset.ccy}`); } catch (e) { toast(e.message, true); }
  });
  document.querySelectorAll('[data-del]').forEach((b) => b.onclick = async () => {
    if (!confirm('Delete trade ' + b.dataset.del + '?')) return;
    try { await api('/trades/' + b.dataset.del, { method: 'DELETE' }); await window.PF.load(); S.tab = 'trades'; await trades(); } catch (e) { toast(e.message, true); }
  });
}

function checks() {
  const c = S.ov.checks, bad = c.filter((x) => !x.ok).length;
  $('pf-body').innerHTML = `<div class="pf-kpis">${kpi('Checks passing', `${c.length - bad} / ${c.length}`, bad ? 'down' : 'up')}${kpi('Trades in ledger', S.ov.n_trades)}${kpi('As of', S.ov.asof.slice(11, 19))}</div>
    <div class="card" style="padding:0"><div class="card-header" style="padding:12px 16px 0"><span class="card-title">Reconciliation and validity checks</span></div>
    ${c.map((x) => `<div class="pf-chk"><span class="pf-dot" style="background:var(${x.ok ? '--green' : '--red'})"></span><span style="flex:1">${x.name}</span><span style="color:var(--text-dim);font-size:10px">${x.detail || ''}</span><b class="${x.ok ? 'up' : 'pf-bad'}">${x.ok ? 'OK' : 'ERROR'}</b></div>`).join('')}</div>`;
}
const TIP = { sharpe: 'excess return per unit of total volatility (annualised)', sortino: 'excess return per unit of downside deviation', calmar: 'annualised return / max drawdown',
  beta: 'sensitivity to the S&P 500', alpha: 'Jensen alpha, annualised: return not explained by beta', info: 'active return / tracking error vs S&P 500', te: 'annualised stdev of return minus benchmark',
  var: 'historical 1-day 95% value at risk', cvar: 'average loss on the worst 5% of days', treynor: 'excess return per unit of beta' };
async function stats() {
  $('pf-body').innerHTML = '<div class="loading" style="height:200px"><div class="spinner"></div>COMPUTING STATISTICS…</div>';
  let d;
  try { d = await api('/stats'); } catch (e) { $('pf-body').innerHTML = `<div class="pf-bad" style="padding:20px">Stats failed: ${e.message}</div>`; return; }
  const p = d.perf, r = d.risk || {};
  const x2 = (v, k = 2) => v == null ? '—' : Number(v).toFixed(k);
  const short = p.n < 60;
  $('pf-body').innerHTML = `
  <div class="card"><div class="card-header"><span class="card-title">Performance since inception (${p.n} trading days, rf ${pc(d.rf, 2)})</span>
    ${short ? '<span class="card-badge" style="color:var(--accent)">SHORT SAMPLE: ratios are noisy, annualised figures extrapolate</span>' : ''}</div>
    <div class="pf-kpis">
    ${kpi('Sharpe', x2(p.sharpe), cls(p.sharpe), TIP.sharpe)}${kpi('Sortino', x2(p.sortino), cls(p.sortino), TIP.sortino)}${kpi('Calmar', x2(p.calmar), '', TIP.calmar)}
    ${kpi('Ann. volatility', pc(p.ann_vol, 1), '', 'daily stdev x sqrt(252)')}${kpi('Max drawdown', pc(p.max_drawdown, 1), 'down', 'peak to trough')}${kpi('Total return', sgn(p.total_return, pc), cls(p.total_return), 'S&P 500 ' + sgn(p.bench_return, pc))}
    ${kpi('Beta', x2(p.beta), '', TIP.beta)}${kpi('Alpha (ann.)', sgn(p.alpha_ann, (v) => pc(v, 1)), cls(p.alpha_ann), 't-stat ' + x2(p.alpha_t, 1) + ' (|t| > 2 needed)')}${kpi('Info ratio', x2(p.info_ratio), cls(p.info_ratio), TIP.info)}
    ${kpi('Tracking error', pc(p.tracking_error, 1), '', TIP.te)}${kpi('R² vs S&P', x2(p.r2), '', 'corr ' + x2(p.corr))}${kpi('Treynor', x2(p.treynor), '', TIP.treynor)}
    ${kpi('VaR 95% (1d)', pc(p.var95, 2), 'down', TIP.var)}${kpi('CVaR 95% (1d)', pc(p.cvar95, 2), 'down', TIP.cvar)}${kpi('Win rate', pc(p.win_rate, 0), '', 'profit factor ' + x2(p.profit_factor))}
    ${kpi('Up capture', pc(p.up_capture, 0), '', 'share of S&P up-days captured')}${kpi('Down capture', pc(p.down_capture, 0), '', 'share of S&P down-days taken')}${kpi('Skew / ex-kurt', x2(p.skew) + ' / ' + x2(p.kurtosis), '', 'return distribution shape')}
    </div></div>
  <div class="card"><div class="card-header"><span class="card-title">Forward-looking risk from holdings (${r.n_obs || 0} days of returns, current weights)</span></div>
    ${r.rows ? `<div class="pf-kpis" style="margin-bottom:12px">${kpi('Portfolio vol (cov)', pc(r.port_vol, 1))}${kpi('Portfolio beta', x2(r.port_beta))}${kpi('1d VaR 95% (param.)', pc(r.var95_1d, 2), 'down')}
      ${kpi('Avg pair correlation', x2(r.avg_corr))}${kpi('Diversification ratio', x2(r.div_ratio), '', 'weighted vols / portfolio vol')}${kpi('Effective # bets', x2(r.eff_n, 1) + ' by weight', '', x2(r.eff_n_risk, 1) + ' by risk')}</div>
    <div class="pf-row"><div><div class="pf-chart" style="height:${Math.max(320, r.rows.length * 18)}px"><canvas id="pf-rc"></canvas></div></div>
    <div><table class="pf-tbl"><thead><tr><th>Ticker</th><th>Weight</th><th>Risk share</th><th>Vol (ann.)</th><th>Beta</th></tr></thead><tbody>
      ${r.rows.map((h) => `<tr><td class="tk">${h.ticker}</td><td>${pc(h.weight, 1)}</td><td class="${h.risk_contrib > h.weight * 1.5 ? 'down' : ''}">${pc(h.risk_contrib, 1)}</td><td>${pc(h.vol, 0)}</td><td>${x2(h.beta)}</td></tr>`).join('')}</tbody></table>
      <div class="pf-stat" style="flex-direction:column;gap:4px;margin-top:10px"><span>Most correlated pairs: ${r.top_pairs.map((q) => `<b>${q.a}/${q.b}</b> ${x2(q.corr)}`).join(' · ')}</span>
      <span>Best diversifiers: ${r.low_pairs.map((q) => `<b>${q.a}/${q.b}</b> ${x2(q.corr)}`).join(' · ')}</span></div></div></div>` : '<div class="pf-msg">Not enough holdings history.</div>'}
  </div>`;
  if (r.rows) {
    S.charts.rc = new Chart($('pf-rc'), { type: 'bar', data: { labels: r.rows.map((h) => h.ticker), datasets: [
      { label: 'Weight %', data: r.rows.map((h) => h.weight * 100), backgroundColor: '#475569', borderWidth: 0 },
      { label: 'Risk share %', data: r.rows.map((h) => h.risk_contrib * 100), backgroundColor: '#f5b83d', borderWidth: 0 }] },
      options: { indexAxis: 'y', responsive: true, maintainAspectRatio: false, plugins: { legend: { labels: { color: '#8190a5', font: { size: 10 }, boxWidth: 10 } } },
        scales: { x: { ticks: { color: '#8190a5', callback: (v) => v + '%' }, grid: { color: '#1c2430' } }, y: { ticks: { color: '#8190a5', font: { size: 9 } }, grid: { display: false } } } } });
  }
}
window.PF.tabs = { hold, trades, checks, stats };
// Open the trade form for a ticker from another page (#27).
window.PF.trade = async (ticker, action = 'BUY') => {
  if (!document.getElementById('pf-body')) window.PF.mount();
  if (!S.ov) await window.PF.load();
  S.tab = 'hold'; window.PF.render();
  setTimeout(() => tradePanel(ticker, action), 0);
};
})();
