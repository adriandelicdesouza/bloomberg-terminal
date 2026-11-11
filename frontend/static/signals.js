// Confluence signals: valuation + regression relative value + momentum + analyst + reversion -> weighted confluence score.
(() => {
const $ = (id) => document.getElementById(id);
const FAM = [['valuation', 'DCF value', 'belief-weighted DCF distribution vs price (sd widened for calibration); left out for banks, insurers and loss-makers, halved for flagged data'],
  ['relative', 'Relative value', 'cross-sectional regression of P/S and P/E on growth, margin, ROE, beta (leave-one-out residual)'],
  ['momentum', 'Momentum', '12-1 month return, 6m trend t-stat, 1y CAPM alpha t-stat'],
  ['analyst', 'Analyst', 'street target upside and recommendation, cross-sectional z'],
  ['reversion', 'Reversion', 'stretch from the 200d regression mean (counts only when |z| > 1)']];
const S = { data: null, w: { valuation: .30, relative: .25, momentum: .20, analyst: .10, reversion: .15 }, widen: 2.5,
  thr: .5, minAgree: 3, sort: 'conviction', dir: 1, center: false, busy: false };
try { S.center = localStorage.getItem('sig-center') === '1'; } catch (e) {}
// Data-quality flags from the engine, in plain words.
const FLAG = {
  financial_company: ['excluded', 'bank, broker or insurer: debt is raw material, so a free-cash-flow DCF does not value it'],
  negative_base_margin: ['excluded', 'operating margin is negative in the base case; this DCF cannot value a loss-maker'],
  no_shares: ['excluded', 'no share count in filings or market data'],
  no_balance_sheet: ['excluded', 'no balance sheet in filings'],
  large_cash_gap: ['half weight', 'operating cash flow differs from NOPAT + D&A by more than 5% of revenue (litigation, receivable sales, content spend); check before trusting'],
  stale_balance_sheet: ['half weight', 'latest balance sheet in filings is more than 400 days old'],
  shares_mismatch: ['half weight', 'filing share count is more than 25% away from market data'],
  high_leverage: ['half weight', 'debt above 50% of capital (often a captive finance arm); debt weight capped at 50%'],
  no_debt_found: ['half weight', 'no debt tag in filings and no market figure: net debt may be understated'],
  debt_from_market: ['info', 'debt taken from market data (includes leases), because filings use non-standard tags'],
  shares_from_market: ['info', 'share count from market cap / price, because filings have no recent count'],
  volatile_margin: ['info', 'operating margin ranged more than 25 points over five years'],
  short_history: ['info', 'fewer than five years of revenue in filings'],
};
const css = `
.sg{display:flex;flex-direction:column;gap:12px;font-family:var(--sans)}
.sg-bar{display:flex;flex-wrap:wrap;gap:10px;align-items:end;padding:12px;border:1px solid var(--border);border-radius:var(--r);background:var(--bg-2)}
.sg-bar label{display:flex;flex-direction:column;gap:3px;font-size:10.5px;letter-spacing:.08em;text-transform:uppercase;color:var(--text-dim)}
.sg-bar label.sg-inline{flex-direction:row;align-items:center;gap:6px;text-transform:none;letter-spacing:0;font-size:12px;color:var(--text)}
.sg-bar input[type=text]{width:280px;text-transform:none}
.sg-grid{display:grid;grid-template-columns:minmax(300px,380px) 1fr;gap:12px;align-items:start}
@media(max-width:1100px){.sg-grid{grid-template-columns:1fr}}
.sg-sl{display:grid;grid-template-columns:120px 1fr 44px;gap:8px;align-items:center;font-size:12px;margin:6px 0}
.sg-sl input{width:100%;margin:0;padding:0;accent-color:var(--accent)}
.sg-sl small{color:var(--text-dim);grid-column:1/-1;margin-top:-4px;font-size:11px}
.sg-t{width:100%;border-collapse:collapse;font-size:12px}
.sg-t th{padding:0;text-align:right;font-weight:500;border-bottom:1px solid var(--border);white-space:nowrap;position:sticky;top:0;background:var(--bg-2);z-index:1}
.sg-t th>span,.sg-t th>button{display:block;width:100%;padding:8px;font:inherit;font-size:10.5px;letter-spacing:.08em;text-transform:uppercase;color:var(--text-dim);text-align:inherit;background:none;border:0}
.sg-t th>button{cursor:pointer}.sg-t th>button:hover{color:var(--text)}
.sg-t th[aria-sort]>button{color:var(--accent)}
.sg-t td{padding:6px 8px;text-align:right;border-bottom:1px solid var(--border);white-space:nowrap}
.sg-t th:first-child,.sg-t td:first-child{text-align:left}
.sg-t tr:hover td{background:var(--bg-3)}
.sg-z{border-radius:4px;padding:2px 6px;font-family:var(--mono)}
.sg-b{border-radius:999px;padding:2px 9px;font-size:10.5px;letter-spacing:.06em;font-weight:600}
.sg-f{display:inline-block;margin-left:4px;padding:0 5px;border-radius:3px;font-size:10px;font-family:var(--mono);cursor:help;border:1px solid var(--border-hi);color:var(--text-dim)}
.sg-f.x{border-color:rgba(248,113,113,.6);color:#f8a1a1}.sg-f.h{border-color:rgba(240,165,0,.6);color:var(--accent)}
.sg-note{color:var(--text-dim);font-size:12px;line-height:1.6}
.sg-kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:8px}
`;
const st = document.createElement('style'); st.textContent = css; document.head.appendChild(st);
const clip = (x) => Math.max(-3, Math.min(3, x));
const f2 = (x, d = 2) => x == null || !isFinite(x) ? '—' : (x > 0 ? '+' : '') + x.toFixed(d);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
function zcell(z) {
  if (z == null) return '<td style="color:var(--text-muted)" aria-label="no data">·</td>';
  const a = Math.min(Math.abs(z) / 3, 1) * .55, c = z > 0 ? '52,211,153' : '248,113,113';
  return `<td><span class="sg-z" style="background:rgba(${c},${a.toFixed(2)})">${f2(z)}</span></td>`;
}
function flags(r) {
  const q = (r.dcf && r.dcf.quality) || [];
  return q.map((k) => { const [lvl, txt] = FLAG[k] || ['info', k]; const c = lvl === 'excluded' ? 'x' : lvl === 'half weight' ? 'h' : '';
    return `<span class="sg-f ${c}" title="${esc(lvl + ': ' + txt)}" aria-label="${esc(lvl + ': ' + txt)}">${esc(k.replace(/_/g, ' '))}</span>`; }).join('');
}
function score(r) {
  const fam = { ...r.families };
  const d = r.dcf, bias = S.data && S.data.dcf_bias;
  delete fam.valuation;
  if (d && d.sd && !(d.excluded || []).length) {
    const ref = S.center && bias != null ? d.price * Math.exp(bias) : d.price;  // centred: price the model would put on the median name
    fam.valuation = clip((d.mean - ref) / (d.sd * S.widen)) * (d.conf ?? 1);
  }
  const ks = Object.keys(fam), tot = ks.reduce((a, k) => a + (S.w[k] || 0), 0);
  if (!ks.length || tot <= 0) return { ...r, fam, score: null, verdict: 'NO DATA', agree: 0, n: 0, mis: null, conviction: 0 };
  const sc = ks.reduce((a, k) => a + (S.w[k] || 0) * fam[k], 0) / tot, sg = sc > 0 ? 1 : -1;
  const agree = ks.filter((k) => fam[k] * sg > S.thr).length;
  let v = 'NEUTRAL';
  if (Math.abs(sc) >= S.thr && agree >= S.minAgree) v = sc > 0 ? 'LONG CANDIDATE' : 'AVOID / TRIM';
  else if (Math.abs(sc) >= S.thr) v = sc > 0 ? 'LEAN LONG' : 'LEAN SHORT';
  const { valuation: va, relative: re, momentum: mo } = fam;
  const mis = va != null && re != null && va * re > 0 && Math.min(Math.abs(va), Math.abs(re)) >= 1 && (mo == null || mo * va > -1) ? (va > 0 ? 'UNDERVALUED' : 'OVERVALUED') : null;
  return { ...r, fam, score: sc, agree, n: ks.length, verdict: v, mis, conviction: sc * agree / ks.length };
}
const VC = { 'LONG CANDIDATE': '52,211,153', 'AVOID / TRIM': '248,113,113', 'LEAN LONG': '52,211,153', 'LEAN SHORT': '248,113,113', 'NEUTRAL': '150,162,180', 'NO DATA': '120,130,145' };
const badge = (v) => `<span class="sg-b" style="background:rgba(${VC[v]},${v.startsWith('LEAN') || v === 'NEUTRAL' || v === 'NO DATA' ? .14 : .28});color:rgb(${VC[v]})">${v}</span>`;
const api = async (p, o) => { const r = await fetch(location.origin + '/api/signals' + p, o && { headers: { 'Content-Type': 'application/json' }, ...o }); const b = await r.json().catch(() => ({})); if (!r.ok) throw new Error(b.detail || r.status); return b; };
window.SIGLIB = { S, FAM, FLAG, score, zcell, flags, badge, f2, esc, api, VC, $ };
})();