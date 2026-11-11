// Confluence signals: valuation + regression relative value + momentum + analyst + reversion -> weighted confluence score.
(() => {
const $ = (id) => document.getElementById(id);
const FAM = [['valuation', 'DCF value', 'belief-weighted DCF distribution vs price (sd widened for calibration)'],
  ['relative', 'Relative value', 'cross-sectional regression of P/S and P/E on growth, margin, ROE, beta (leave-one-out residual)'],
  ['momentum', 'Momentum', '12-1 month return, 6m trend t-stat, 1y CAPM alpha t-stat'],
  ['analyst', 'Analyst', 'street target upside and recommendation, cross-sectional z'],
  ['reversion', 'Reversion', 'stretch from the 200d regression mean (counts only when |z| > 1)']];
const S = { data: null, w: { valuation: .30, relative: .25, momentum: .20, analyst: .10, reversion: .15 }, widen: 2.5, thr: .5, minAgree: 3, sort: 'conviction', busy: false };
const css = `
.sg{display:flex;flex-direction:column;gap:12px;font-family:var(--sans)}
.sg-bar{display:flex;flex-wrap:wrap;gap:10px;align-items:end;padding:12px;border:1px solid var(--border);border-radius:var(--r);background:var(--bg-2)}
.sg-bar label{display:flex;flex-direction:column;gap:3px;font-size:9px;letter-spacing:.1em;text-transform:uppercase;color:var(--text-dim)}
.sg-bar input[type=text]{width:280px;text-transform:none}
.sg-grid{display:grid;grid-template-columns:minmax(300px,380px) 1fr;gap:12px;align-items:start}
@media(max-width:1100px){.sg-grid{grid-template-columns:1fr}}
.sg-sl{display:grid;grid-template-columns:110px 1fr 38px;gap:8px;align-items:center;font-size:11px;margin:6px 0}
.sg-sl input{width:100%;margin:0;padding:0;accent-color:var(--accent)}
.sg-sl small{color:var(--text-dim);grid-column:1/-1;margin-top:-4px;font-size:10px}
.sg-t{width:100%;border-collapse:collapse;font-size:11px}
.sg-t th{padding:8px;text-align:right;font-size:9px;letter-spacing:.1em;text-transform:uppercase;color:var(--text-dim);font-weight:500;border-bottom:1px solid var(--border);cursor:pointer;white-space:nowrap}
.sg-t td{padding:6px 8px;text-align:right;border-bottom:1px solid var(--border);white-space:nowrap}
.sg-t th:first-child,.sg-t td:first-child{text-align:left}
.sg-t tr:hover td{background:var(--bg-3)}
.sg-z{border-radius:4px;padding:2px 6px;font-family:var(--mono)}
.sg-b{border-radius:999px;padding:2px 9px;font-size:9px;letter-spacing:.08em;font-weight:600}
.sg-note{color:var(--text-dim);font-size:11px;line-height:1.6}
.sg-kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px}
`;
const st = document.createElement('style'); st.textContent = css; document.head.appendChild(st);
const clip = (x) => Math.max(-3, Math.min(3, x));
const f2 = (x, d = 2) => x == null ? '—' : (x > 0 ? '+' : '') + x.toFixed(d);
function zcell(z) {
  if (z == null) return '<td style="color:var(--text-muted)">·</td>';
  const a = Math.min(Math.abs(z) / 3, 1) * .55, c = z > 0 ? '52,211,153' : '248,113,113';
  return `<td><span class="sg-z" style="background:rgba(${c},${a.toFixed(2)})">${f2(z)}</span></td>`;
}
function score(r) {
  const fam = { ...r.families };
  if (r.dcf && r.dcf.sd) fam.valuation = clip((r.dcf.mean - r.dcf.price) / (r.dcf.sd * S.widen));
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
const VC = { 'LONG CANDIDATE': '52,211,153', 'AVOID / TRIM': '248,113,113', 'LEAN LONG': '52,211,153', 'LEAN SHORT': '248,113,113', 'NEUTRAL': '129,144,165', 'NO DATA': '75,88,107' };
const badge = (v) => `<span class="sg-b" style="background:rgba(${VC[v]},${v.startsWith('LEAN') || v === 'NEUTRAL' || v === 'NO DATA' ? .14 : .28});color:rgb(${VC[v]})">${v}</span>`;
const api = async (p, o) => { const r = await fetch(location.origin + '/api/signals' + p, o && { headers: { 'Content-Type': 'application/json' }, ...o }); const b = await r.json().catch(() => ({})); if (!r.ok) throw new Error(b.detail || r.status); return b; };
window.SIGLIB = { S, FAM, score, zcell, badge, f2, api, VC, $ };
})();
