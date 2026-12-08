function esc(v) { return String(v == null ? '' : v).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]); }
const $ = (id) => document.getElementById(id);
const state = { snap: null, quoteDone: false };

async function api(path, opts = {}) {
  const res = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.detail || `HTTP ${res.status}`);
  return body;
}

function fmt(x, d = 4) { return x === null || x === undefined || Number.isNaN(x) ? "--" : Number(x).toFixed(d); }
function pct(x, d = 2) { return x === null || x === undefined ? "--" : (x * 100).toFixed(d) + "%"; }

function renderNotes(target, notes) {
  target.innerHTML = "";
  (notes || []).forEach((n) => {
    const div = document.createElement("div");
    div.className = "note " + (n.level === "warn" ? "warn" : n.level === "error" ? "error" : "");
    div.innerHTML = `<b>${esc(n.title)}</b>${esc(n.text)}`;
    target.appendChild(div);
  });
}

function setStatus(msg) { $("fetch-status").textContent = msg || ""; }

function inputsFromForm() {
  const expiry = $("expiry").value;
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const exp = expiry ? new Date(expiry + "T00:00:00") : null;
  const days = exp ? Math.max(0, Math.round((exp - today) / 86400000)) : 0;
  return {
    spot: parseFloat($("spot").value),
    strike: parseFloat($("strike").value),
    t: days / 365,
    days,
    rate: parseFloat($("rate").value),
    vol: parseFloat($("vol").value),
    q: parseFloat($("q").value) || 0,
    option_type: $("opt-type").value,
    exercise: $("exercise").value,
    steps: parseInt($("steps").value, 10) || 300,
    market: parseFloat($("market").value) || null,
  };
}

async function loadQuote(ticker) {
  try {
    const q = await api(`/api/options/quote/${ticker}`);
    $("q-ticker").textContent = q.ticker;
    $("q-price").textContent = fmt(q.price, 2);
    const chg = q.change_pct;
    const chgEl = $("q-chg");
    chgEl.textContent = chg === null || chg === undefined ? "" : `${chg >= 0 ? "+" : ""}${chg.toFixed(2)}%`;
    chgEl.className = "q-chg " + (chg > 0 ? "up" : chg < 0 ? "down" : "");
    $("q-src").textContent = q.source === "bloomberg-terminal" ? "via terminal" : "via yfinance";
    if (!$("spot").dataset.touched) $("spot").value = q.price.toFixed(2);
    // Dividend yield (#29): pre-fill q from the data feed, or say plainly that 0 is an assumption.
    const dy = q.dividend_yield;
    if (!$("q").dataset.touched) {
      $("q").value = dy ? dy.value.toFixed(4) : "0";
      $("q-note").textContent = dy ? `${(dy.value * 100).toFixed(2)}% · ${dy.source} · as of ${dy.as_of}` : "assumed 0 (no dividend data)";
    }
    return q;
  } catch (e) {
    $("q-price").textContent = "n/a";
    setStatus("Quote unavailable: " + e.message);
    return null;
  }
}

async function loadMarket(ticker, expiry) {
  const qs = expiry ? `?expiry=${expiry}` : "";
  const snap = await api(`/api/options/market/${ticker}${qs}`);
  state.snap = snap;
  if (snap.spot) $("spot").value = snap.spot.toFixed(2);
  if (snap.risk_free_rate !== null) $("rate").value = snap.risk_free_rate.toFixed(4);
  if (snap.realized_vol !== null) $("vol").value = snap.realized_vol.toFixed(4);
  if (snap.expiry) $("expiry").value = snap.expiry;
  $("strike").value = Math.round(snap.spot || 100);
  renderNotes($("explain"), snap.explanations);
  fillMarketFromChain();
  return snap;
}

async function loadExpiries(ticker) {
  const data = await api(`/api/options/expiries/${ticker}`);
  const today = new Date().toISOString().slice(0, 10);
  const list = data.expiries.filter((d) => d >= today);
  $("expiry").innerHTML = list.map((d) => `<option value="${esc(d)}">${esc(d)}</option>`).join("");
  return list;
}

function fillMarketFromChain() {
  const snap = state.snap;
  if (!snap) return;
  const k = parseFloat($("strike").value);
  const type = $("opt-type").value;
  const row = snap.rows.find((r) => r.type === type && Math.abs(r.strike - k) < 1e-6);
  $("market").value = row && row.mid ? row.mid.toFixed(2) : "";
  $("r-market").textContent = row && row.mid ? fmt(row.mid, 2) : "no quote";
}

async function fetchTicker() {
  const ticker = $("ticker").value.trim().toUpperCase();
  if (!ticker) return;
  try { localStorage.setItem("term.ticker", ticker); } catch (e) { /* private mode */ }
  try { if (window.parent !== window && window.parent.setTicker) window.parent.setTicker(ticker); } catch (e) { /* not embedded */ }
  setStatus("Fetching " + ticker + "...");
  try {
    await loadQuote(ticker);
    const expiries = await loadExpiries(ticker);
    await loadMarket(ticker, expiries[0]);
    setStatus(`Loaded ${ticker}. ${state.snap.rows.length} option rows.`);
    drawSmile();
    await calculate();
  } catch (e) {
    setStatus("Fetch failed: " + e.message);
  }
}
async function calculate() {
  const v = inputsFromForm();
  if (!(v.spot > 0 && v.strike > 0 && v.vol > 0) || v.t <= 0) {
    $("t-hint").textContent = "Need spot, strike, vol and a future expiry.";
    return;
  }
  $("t-hint").textContent = `Time to expiry: ${v.days} days (${v.t.toFixed(4)} years).`;
  const body = {
    spot: v.spot, strike: v.strike, t: v.t, rate: v.rate, vol: v.vol, q: v.q,
    option_type: v.option_type, exercise: v.exercise, steps: v.steps, market_price: v.market,
  };
  try {
    const r = await api("/api/options/price", { method: "POST", body: JSON.stringify(body) });
    $("r-price").textContent = fmt(r.price, 4);
    $("r-method").textContent = r.method;
    $("r-split").textContent = `${fmt(r.intrinsic, 2)} / ${fmt(r.time_value, 2)}`;
    $("r-em").textContent = r.expected_move ? `Expected move about ±${fmt(r.expected_move.dollars, 2)} (${fmt(r.expected_move.pct, 1)}%) by expiry` : "";
    const g = r.greeks;
    const rows = [
      ["Delta", g.delta, "Change in option price per 1 move in spot."],
      ["Gamma", g.gamma, "How fast delta itself changes per 1 move in spot."],
      ["Theta / day", g.theta_per_day, "Price change per calendar day, all else equal. Usually negative."],
      ["Vega / vol pt", g.vega_per_vol_point, "Price change per 1 point (1%) of vol."],
      ["Rho / rate pt", g.rho_per_rate_point, "Price change per 1 point (1%) of rate."],
    ];
    $("greek-rows").innerHTML = rows
      .map(([n, val, why]) => `<tr><td>${n}</td><td class="num">${fmt(val, 4)}</td><td class="why">${why}</td></tr>`)
      .join("");
    if (r.comparison) {
      $("r-market").textContent = fmt(r.comparison.market_price, 2);
      const pctTxt = r.comparison.price_gap_pct === null ? "" : ` (${pct(r.comparison.price_gap_pct, 1)})`;
      $("r-gap").textContent = `Model minus market: ${fmt(r.comparison.price_gap, 3)}${pctTxt}`;
    } else {
      $("r-gap").textContent = "";
    }
    renderNotes($("explain"), [...(state.snap ? state.snap.explanations : []), ...r.explanations]);
  } catch (e) {
    renderNotes($("explain"), [{ level: "error", title: "Pricing failed", text: e.message }]);
  }
}

async function solveIV() {
  const v = inputsFromForm();
  if (!v.market) { $("r-iv").textContent = "no market price"; return; }
  try {
    const r = await api("/api/options/iv", { method: "POST", body: JSON.stringify({
      market_price: v.market, spot: v.spot, strike: v.strike, t: v.t, rate: v.rate, q: v.q, option_type: v.option_type,
    }) });
    $("r-iv").textContent = r.iv === null ? "no solution" : pct(r.iv, 2);
    renderNotes($("explain"), r.explanations);
  } catch (e) {
    $("r-iv").textContent = "error";
  }
}

function drawSmile() {
  const snap = state.snap;
  if (!snap) return;
  const pts = snap.rows.filter((r) => r.market_iv && r.market_iv > 0);
  const traces = ["call", "put"].map((typ) => {
    const p = pts.filter((r) => r.type === typ).sort((a, b) => a.strike - b.strike);
    return { x: p.map((r) => r.strike), y: p.map((r) => r.market_iv * 100), mode: "markers+lines", name: typ };
  });
  if (snap.spot) traces.push({ x: [snap.spot, snap.spot], y: [0, Math.max(10, ...pts.map((r) => r.market_iv * 100))], mode: "lines", name: "spot", line: { dash: "dot", color: "#8a94a6" } });
  Plotly.newPlot("smile-chart", traces, {
    paper_bgcolor: "#06080c", plot_bgcolor: "#0b0f15", font: { family: "IBM Plex Mono, monospace", size: 10, color: "#dde3ec" },
    xaxis: { title: "Strike" }, yaxis: { title: "Implied vol (%)" }, margin: { t: 20, r: 20, b: 50, l: 60 },
  }, { responsive: true, displaylogo: false });
  if (!pts.length) {
    renderNotes($("explain"), [{ level: "warn", title: "No smile", text: "Chain has no market IV for this expiry." }]);
  }
}

// ---------- benchmarks ----------
const BAND_COLOR = { low: "#5fa8ff", ok: "#4caf50", warn: "#e0b040", bad: "#e05050" };
const BANDS = {
  iv:   [[20, "low", "Calm, cheap options"], [30, "ok", "Normal for a mega-cap"], [40, "warn", "Elevated, event likely"],
         [60, "bad", "Stressed / pre-event"], [Infinity, "bad", "Crisis level"]],
  skew: [[3, "low", "Flat, little crash fear"], [6, "ok", "Normal single-stock skew"], [10, "warn", "Heavy put hedging"],
         [Infinity, "bad", "Fear, paying up for protection"]],
  term: [[-0.10, "low", "Steep contango, calm now"], [0.10, "ok", "Normal / flat"], [0.25, "warn", "Near-term event priced"],
         [Infinity, "bad", "Strong inversion, imminent event"]],
  move: [[3, "low", "Below typical earnings move"], [6, "ok", "In line with typical earnings move (3-6%)"],
         [Infinity, "warn", "Above typical earnings move, options rich"]],
};
function band(kind, v) {
  if (v == null || isNaN(v)) return null;
  for (const [hi, cls, txt] of BANDS[kind]) if (v < hi) return { cls, txt };
  return null;
}
function renderBenchmarks(s) {
  const pe = (s.per_expiry || []).filter((e) => e.atm_iv_pct != null).sort((a, b) => a.dte - b.dte);
  const rows = [];
  const add = (metric, exp, val, b) => { if (b) rows.push(`<tr><td>${metric}</td><td>${exp}</td><td class="num">${val}</td><td style="color:${BAND_COLOR[b.cls]}">${b.txt}</td></tr>`); };
  pe.forEach((e) => {
    add("ATM IV", `${e.expiry} (${e.dte}d)`, e.atm_iv_pct.toFixed(1) + "%", band("iv", e.atm_iv_pct));
    if (e.skew_pts != null) add("Skew", `${e.expiry} (${e.dte}d)`, e.skew_pts.toFixed(1) + " pts", band("skew", e.skew_pts));
    if (e.expected_move_pct != null) add("Expected move", `${e.expiry} (${e.dte}d)`, "±" + e.expected_move_pct.toFixed(1) + "%", band("move", e.expected_move_pct));
  });
  if (pe.length >= 2) {
    const f = pe[0], l = pe[pe.length - 1], r = f.atm_iv_pct / l.atm_iv_pct - 1;
    add("Term structure", `${f.dte}d vs ${l.dte}d`, (r >= 0 ? "+" : "") + (r * 100).toFixed(0) + "%", band("term", r));
  }
  const cells = (s.z_iv || []).flat().filter((v) => v != null);
  const junk = cells.filter((v) => v > 1.0).length;
  if (cells.length) {
    const share = junk / cells.length;
    add("Data quality", "IV > 100% cells", (share * 100).toFixed(0) + "%",
      share > 0.15 ? { cls: "bad", txt: "Many wing quotes look bad, ignore the peaks" }
      : share > 0 ? { cls: "warn", txt: "Some suspect wing quotes" } : { cls: "ok", txt: "Clean" });
  }
  const div = document.createElement("div");
  div.innerHTML = `<h2>Benchmarks</h2><table class="greeks"><thead><tr><th>Metric</th><th>Expiry</th><th>Value</th><th>Where you stand</th></tr></thead><tbody>${rows.join("")}</tbody></table>
<p class="hint">Bands are rules of thumb for large, stable stocks. IV rank (IV vs this stock's own 1-yr range) is not shown yet; it needs IV history.</p>`;
  $("surface-table").appendChild(div);
}

async function buildSurface() {
  const ticker = $("ticker").value.trim().toUpperCase();
  const n = parseInt($("n-exp").value, 10) || 6;
  $("surface-explain").innerHTML = '<p class="hint">Building surface. Several expiries take a moment...</p>';
  try {
    const s = await api(`/api/options/surface/${ticker}?n_expiries=${n}`);
    Plotly.newPlot("surface-chart", [{
      type: "surface", x: s.x_strikes, y: s.y_dte, z: s.z_iv.map((row) => row.map((v) => (v === null ? null : v * 100))),
      colorscale: "Viridis", colorbar: { title: "IV %" }, connectgaps: false,
    }], {
      paper_bgcolor: "#06080c", font: { family: "IBM Plex Mono, monospace", size: 10, color: "#dde3ec" }, margin: { t: 10, r: 10, b: 10, l: 10 },
      scene: { xaxis: { title: { text: "Strike ($)" } }, yaxis: { title: { text: "Days to expiry" } }, zaxis: { title: { text: "IV %" } } },
    }, { responsive: true, displaylogo: false });
    $("surface-explain").innerHTML = "";
    renderNotes($("surface-explain"), s.explanations);
    renderNotes($("surface-read"), s.read);
    const srows = (s.per_expiry || []).map((e) => `<tr><td>${e.expiry}</td><td class="num">${e.dte}</td><td class="num">${e.atm_iv_pct == null ? "--" : e.atm_iv_pct.toFixed(1) + "%"}</td><td class="num">${e.skew_pts == null ? "--" : e.skew_pts.toFixed(1)}</td><td class="num">${e.expected_move_pct == null ? "--" : "±" + e.expected_move_pct.toFixed(1) + "%"}</td></tr>`).join("");
    $("surface-table").innerHTML = `<table class="greeks"><thead><tr><th>Expiry</th><th>Days</th><th>ATM IV</th><th>Skew (pts)</th><th>Expected move</th></tr></thead><tbody>${srows}</tbody></table>`;
    renderBenchmarks(s);
    const slices = s.slices.map((x) => `${x.expiry} (${x.dte}d): ${x.points} pts, ${x.skipped} dropped`).join(" | ");
    const sl = document.createElement("div");
    sl.className = "hint";
    sl.textContent = "Slices: " + slices;
    $("surface-explain").appendChild(sl);
  } catch (e) {
    $("surface-explain").innerHTML = "";
    $("surface-read").innerHTML = "";
    $("surface-table").innerHTML = "";
    renderNotes($("surface-explain"), [{ level: "error", title: "Surface failed", text: e.message }]);
  }
}
// ---------- wiring ----------
["spot", "vol", "rate", "q", "strike", "opt-type", "exercise", "steps", "expiry"].forEach((id) => {
  $(id).addEventListener("change", () => { if (id === "strike" || id === "opt-type") fillMarketFromChain(); if (id === "expiry") loadMarket($("ticker").value.trim().toUpperCase(), $("expiry").value).then(drawSmile).then(calculate); else calculate(); });
});
$("spot").addEventListener("input", () => { $("spot").dataset.touched = "1"; });
$("q").addEventListener("input", () => { $("q").dataset.touched = "1"; $("q-note").textContent = "entered by you"; });
$("btn-fetch").addEventListener("click", fetchTicker);
$("btn-calc").addEventListener("click", calculate);
$("btn-iv").addEventListener("click", solveIV);
$("btn-surface").addEventListener("click", buildSurface);
$("ticker").addEventListener("keydown", (e) => { if (e.key === "Enter") fetchTicker(); });
// Shared ticker with the terminal (#27): pre-fill from it, and report the ticker used here.
(() => {
  let shared = "";
  try { shared = localStorage.getItem("term.ticker") || ""; } catch (e) { /* private mode */ }
  if (shared && /^[A-Z0-9.\-^=]{1,12}$/.test(shared)) $("ticker").value = shared;
  window.addEventListener("message", (e) => {
    if (e.origin === location.origin && e.data && e.data.type === "ticker" && e.data.ticker && e.data.ticker !== $("ticker").value) {
      $("ticker").value = e.data.ticker; fetchTicker();
    }
  });
})();

fetchTicker();