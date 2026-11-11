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
  $('pf-body').innerHTML = `<div class="card" style="padding:0;display:flex;flex-direction:column;min-height:0">
    <div class="card-header" style="padding:12px 16px 0"><span class="card-title">Holdings (${rows.length})</span>
      <input class="term-input" id="pf-filter" placeholder="filter ticker, group, industry" value="${S.filter}" style="max-width:240px;text-transform:none;font-size:11px;padding:5px 10px"></div>
    <div style="overflow:auto;max-height:calc(100vh - 210px)"><table class="pf-tbl"><thead><tr>${COLS.map(([key, l]) => `<th data-s="${key}">${l}${S.sort.k === key ? (S.sort.d > 0 ? ' ▲' : ' ▼') : ''}</th>`).join('')}</tr></thead>
    <tbody>${rows.map((h) => `<tr>${COLS.map(([key]) => cell(h, key)).join('')}</tr>`).join('')}</tbody>
    <tfoot><tr style="font-weight:600"><td>Total</td><td></td><td></td><td>${pc(tot('weight'), 1)}</td><td></td><td></td><td></td><td></td><td>${usd(tot('mv'))}</td><td></td><td>${usd(tot('cost'))}</td><td></td><td></td><td></td><td></td><td></td>
    <td class="${cls(tot('realized'))}">${usd(tot('realized'))}</td><td class="${cls(tot('unrealized'))}">${usd(tot('unrealized'))}</td><td class="${cls(tot('total'))}">${usd(tot('total'))}</td></tr></tfoot></table></div></div>
    <div class="pf-msg" id="pf-msg">Set a TFS target to see TFS upside. Street targets are analyst mean targets. Prices in USD (CAD listings converted).</div>`;
  $('pf-filter').oninput = (e) => { S.filter = e.target.value; const p = e.target.selectionStart; hold(); const el = $('pf-filter'); el.focus(); el.setSelectionRange(p, p); };
  document.querySelectorAll('#pf-body th[data-s]').forEach((th) => th.onclick = () => { const key = th.dataset.s; S.sort = { k: key, d: S.sort.k === key ? -S.sort.d : -1 }; hold(); });
  document.querySelectorAll('[data-tfs]').forEach((i) => i.onchange = async () => {
    try { await api('/targets/' + i.dataset.tfs, { method: 'PUT', body: JSON.stringify({ value: i.value.trim() === '' ? null : Number(i.value) }) }); await window.PF.load(); S.tab = 'hold'; } catch (e) { toast(e.message, true); }
  });
  document.querySelectorAll('[data-grp]').forEach((i) => i.onchange = async () => {
    await api('/groups/' + i.dataset.grp, { method: 'PUT', body: JSON.stringify({ value: i.value }) }); await window.PF.load(); S.tab = 'hold';
  });
}

async function trades() {
  $('pf-body').innerHTML = '<div class="loading" style="height:160px"><div class="spinner"></div>LOADING TRADES…</div>';
  const t = await api('/trades');
  const today = new Date().toISOString().slice(0, 10);
  const rows = t.rows.slice().reverse();
  $('pf-body').innerHTML = `
  <div class="card"><div class="card-header"><span class="card-title">New trade</span></div>
    <div class="pf-form">
      <label>Date<input class="term-input" id="t-date" type="date" value="${today}" style="text-transform:none"></label>
      <label>Ticker<input class="term-input" id="t-tk" placeholder="AAPL" style="width:90px"></label>
      <label>Action<select class="term-input" id="t-act" style="width:90px"><option>BUY</option><option>SELL</option></select></label>
      <label>Quantity<input class="term-input" id="t-qty" type="number" min="0" step="any" style="width:90px"></label>
      <label>Fill price (blank = market)<input class="term-input" id="t-px" type="number" min="0" step="any" style="width:150px"></label>
      <button class="term-btn" id="t-add">RECORD TRADE</button>
    </div>
    <div class="pf-msg" id="pf-msg" style="margin-top:8px"></div>
    <div class="pf-stat"><span>Cash <b>${usd(t.cash)}</b></span><span>Realized <b class="${cls(t.realized)}">${usd(t.realized)}</b></span><span>${rows.length} trades</span></div>
  </div>
  <div class="card" style="padding:0"><div style="overflow:auto;max-height:calc(100vh - 360px)"><table class="pf-tbl"><thead><tr>
    <th>ID</th><th>Date</th><th>Ticker</th><th>Action</th><th>Qty</th><th>Fill</th><th>Shares after</th><th>Cost basis after</th><th>Realized</th><th>Validation</th><th></th></tr></thead><tbody>
    ${rows.map((r) => `<tr><td style="color:var(--text-dim)">${r.id}</td><td style="text-align:left">${r.date}</td><td class="tk" style="text-align:left">${r.ticker}</td>
      <td class="${r.action === 'BUY' ? 'up' : 'down'}" style="text-align:left">${r.action}</td><td>${num(r.quantity, r.quantity % 1 ? 2 : 0)}</td><td>${usd(r.fill_price)}</td>
      <td>${num(r.shares_after, r.shares_after % 1 ? 2 : 0)}</td><td>${usd(r.cost_basis_after)}</td><td class="${cls(r.realized)}">${r.action === 'SELL' ? sgn(r.realized, (x) => usd(x)) : ''}</td>
      <td class="${r.validation === 'OK' ? 'up' : 'pf-bad'}">${r.validation}</td><td><button class="del-btn" data-del="${r.id}">DEL</button></td></tr>`).join('')}
    </tbody></table></div></div>`;
  $('t-add').onclick = async () => {
    const px = $('t-px').value;
    try {
      const r = await api('/trades', { method: 'POST', body: JSON.stringify({ date: $('t-date').value, ticker: $('t-tk').value, action: $('t-act').value, quantity: Number($('t-qty').value), fill_price: px ? Number(px) : null }) });
      await window.PF.load(); S.tab = 'trades'; await trades(); toast(`Recorded ${r.trade.action} ${r.trade.quantity} ${r.trade.ticker} @ ${usd(r.trade.fill_price)}`);
    } catch (e) { toast(e.message, true); }
  };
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
window.PF.tabs = { hold, trades, checks };
})();
