const $ = (id) => document.getElementById(id);
const state = { snap: null, quoteDone: false, qSource: null };

// Shows where q came from. A blank field means no yield was sourced or typed, so q = 0 is assumed (#14).
function renderQNote() {
  const el = $("q-note");
  if ($("q").value.trim() === "") {
    el.textContent = "q = 0 assumed: no dividend yield sourced";
    el.className = "q-note warn";
  } else {
    el.textContent = state.qSource ? `q from ${state.qSource}` : "q typed by hand";
    el.className = "q-note";
  }
}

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
    div.innerHTML = `<b>${n.title}</b>${n.text}`;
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
    q: Number.isFinite(parseFloat($("q").value)) ? parseFloat($("q").value) : null,
    option_type: $("opt-type").value,
    exercise: $("exercise").value,
    steps: parseInt($("steps").value, 10) || 300,
    market: parseFloat($("market").value) || null,
  };
}

async function loadQuote(ticker) {
  try {
    const q = await api(`/api/quote/${ticker}`);
    $("q-ticker").textContent = q.ticker;
    $("q-price").textContent = fmt(q.price, 2);
    const chg = q.change_pct;
    const chgEl = $("q-chg");
    chgEl.textContent = chg === null || chg === undefined ? "" : `${chg >= 0 ? "+" : ""}${chg.toFixed(2)}%`;
    chgEl.className = "q-chg " + (chg > 0 ? "up" : chg < 0 ? "down" : "");
    $("q-src").textContent = q.source === "bloomberg-terminal" ? "via terminal" : "via yfinance";
    if (!$("spot").dataset.touched) $("spot").value = q.price.toFixed(2);
    return q;
  } catch (e) {
    $("q-price").textContent = "n/a";
    setStatus("Quote unavailable: " + e.message);
    return null;
  }
}

async function loadMarket(ticker, expiry) {
  const qs = expiry ? `?expiry=${expiry}` : "";
  const snap = await api(`/api/market/${ticker}${qs}`);
  state.snap = snap;
  if (snap.spot) $("spot").value = snap.spot.toFixed(2);
  if (snap.risk_free_rate !== null) $("rate").value = snap.risk_free_rate.toFixed(4);
  if (snap.realized_vol !== null) $("vol").value = snap.realized_vol.toFixed(4);
  if (snap.dividend_yield !== null && snap.dividend_yield !== undefined) {
    $("q").value = snap.dividend_yield.toFixed(4);
    state.qSource = snap.dividend_source;
  } else {
    $("q").value = "";
    state.qSource = null;
  }
  renderQNote();
  if (snap.expiry) $("expiry").value = snap.expiry;
  const quoted = [...new Set(snap.rows.filter((r) => r.mid).map((r) => r.strike))];
  $("strike").value = quoted.length
    ? quoted.reduce((a, b) => (Math.abs(b - snap.spot) < Math.abs(a - snap.spot) ? b : a))
    : Math.round(snap.spot || 100);
  renderNotes($("explain"), snap.explanations);
  fillMarketFromChain();
  return snap;
}

async function loadExpiries(ticker) {
  const data = await api(`/api/expiries/${ticker}`);
  const today = new Date().toISOString().slice(0, 10);
  const list = data.expiries.filter((d) => d > today)  // today's expiry is already settled after the close;
  $("expiry").innerHTML = list.map((d) => `<option value="${d}">${d}</option>`).join("");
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

// One input: choose the expiry for the user (about a month out) unless they picked one under Advanced.
function pickExpiry(ticker, list) {
  if (state.ticker === ticker && state.userExpiry && list.includes(state.userExpiry)) return state.userExpiry;
  state.ticker = ticker; state.userExpiry = null;
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const dte = (d) => Math.round((new Date(d + "T00:00:00") - today) / 86400000);
  return list.find((d) => dte(d) >= 21) || list[list.length - 1];
}

async function fetchTicker() {
  const ticker = $("ticker").value.trim().toUpperCase();
  if (!ticker) return;
  setStatus("Fetching " + ticker + "...");
  const gen = (state.gen = (state.gen || 0) + 1);  // a newer Analyze supersedes this one
  try {
    await loadQuote(ticker);
    const expiries = await loadExpiries(ticker);
    if (gen !== state.gen) return;
    await loadMarket(ticker, pickExpiry(ticker, expiries));
    if (gen !== state.gen) return;
    setStatus(`Loaded ${ticker}. ${state.snap.rows.length} option rows.`);
    drawSmile();
    await calculate();
  } catch (e) {
    setStatus("Fetch failed: " + e.message);
    return;
  }
  if (gen !== state.gen) return;
  await runInsights();
}

// Every section reads the same inputs; each fails on its own without blocking the others.
async function runInsights() {
  const jobs = [solveIV(), showImplied(), buildSurface()];
  if (window.runCombined) jobs.push(window.runCombined());
  await Promise.allSettled(jobs);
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
    const r = await api("/api/price", { method: "POST", body: JSON.stringify(body) });
    $("r-price").textContent = fmt(r.price, 4);
    $("r-method").textContent = r.method;
    $("r-split").textContent = `${fmt(r.intrinsic, 2)} / ${fmt(r.time_value, 2)}`;
    $("r-em").textContent = r.expected_move ? `Risk-neutral expected move about ±${fmt(r.expected_move.dollars, 2)} (${fmt(r.expected_move.pct, 1)}%) by expiry` : "";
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
    const r = await api("/api/iv", { method: "POST", body: JSON.stringify({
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
    paper_bgcolor: "#171b21", plot_bgcolor: "#0c0f13", font: { color: "#e6e9ef" },
    xaxis: { title: "Strike" }, yaxis: { title: "Implied vol (%)" }, margin: { t: 20, r: 20, b: 50, l: 60 },
  }, { responsive: true, displaylogo: false });
  if (!pts.length) {
    renderNotes($("explain"), [{ level: "warn", title: "No smile", text: "Chain has no market IV for this expiry." }]);
  }
}

async function buildSurface() {
  const ticker = $("ticker").value.trim().toUpperCase();
  const n = parseInt($("n-exp").value, 10) || 6;
  $("surface-explain").innerHTML = '<p class="hint">Building surface. Several expiries take a moment...</p>';
  try {
    const s = await api(`/api/surface/${ticker}?n_expiries=${n}`);
    Plotly.newPlot("surface-chart", [{
      type: "surface", x: s.x_strikes, y: s.y_dte, z: s.z_iv.map((row) => row.map((v) => (v === null ? null : v * 100))),
      colorscale: "Viridis", colorbar: { title: "IV %" }, connectgaps: false,
    }], {
      paper_bgcolor: "#171b21", font: { color: "#e6e9ef" }, margin: { t: 10, r: 10, b: 10, l: 10 },
      scene: { xaxis: { title: "Strike" }, yaxis: { title: "Days to expiry" }, zaxis: { title: "IV %" } },
    }, { responsive: true, displaylogo: false });
    $("surface-explain").innerHTML = "";
    renderNotes($("surface-explain"), s.explanations);
    renderNotes($("surface-read"), s.read);
    const srows = (s.per_expiry || []).map((e) => `<tr><td>${e.expiry}</td><td class="num">${e.dte}</td><td class="num">${e.atm_iv_pct == null ? "--" : e.atm_iv_pct.toFixed(1) + "%"}</td><td class="num">${e.skew_pts == null ? "--" : e.skew_pts.toFixed(1)}</td><td class="num">${e.expected_move_pct == null ? "--" : "±" + e.expected_move_pct.toFixed(1) + "%"}</td></tr>`).join("");
    $("surface-table").innerHTML = `<table class="greeks"><thead><tr><th>Expiry</th><th>Days</th><th>ATM IV</th><th>Skew (pts)</th><th>Expected move</th></tr></thead><tbody>${srows}</tbody></table>`;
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
  $(id).addEventListener("change", () => { if (id === "strike" || id === "opt-type") fillMarketFromChain(); if (id === "expiry") { state.userExpiry = $("expiry").value; } if (id === "expiry") loadMarket($("ticker").value.trim().toUpperCase(), $("expiry").value).then(drawSmile).then(calculate).then(runInsights); else calculate().then(solveIV); });
});
$("spot").addEventListener("input", () => { $("spot").dataset.touched = "1"; });
$("q").addEventListener("input", () => { state.qSource = null; renderQNote(); });
renderQNote();
$("go-form").addEventListener("submit", (e) => { e.preventDefault(); fetchTicker(); });

fetchTicker();

async function showImplied() {
  const ticker = $("ticker").value.trim().toUpperCase();
  const expiry = $("expiry").value;
  if (!ticker) return;
  $("implied-status").textContent = "Reading the chain...";
  $("implied-cards").innerHTML = "";
  try {
    const d = await api(`/api/implied/${encodeURIComponent(ticker)}` + (expiry ? `?expiry=${expiry}` : ""));
    $("implied-status").textContent = `${d.ticker}, expires ${d.expiry} (${d.days} days). ${d.usable_strikes} strikes passed the quote checks.`;
    const move = (p) => ((p / d.spot - 1) * 100).toFixed(1) + "% vs spot";
    const p = d.percentiles;
    const card = (label, value, sub, big) =>
      `<div class="card${big ? " big" : ""}"><div class="label">${label}</div><div class="value small">${value}</div><div class="sub">${sub || ""}</div></div>`;
    $("implied-cards").innerHTML =
      card("Median price", fmt(d.median, 2), move(d.median), true) +
      card("Middle half (25th to 75th)", `${fmt(p["25"], 2)} to ${fmt(p["75"], 2)}`, "half of outcomes land here") +
      card("Wide range (5th to 95th)", `${fmt(p["5"], 2)} to ${fmt(p["95"], 2)}`, "nine in ten outcomes") +
      card("Chance above spot", d.prob_above_spot === null ? "--" : pct(d.prob_above_spot, 1), d.prob_below_spot === null ? "" : `below: ${pct(d.prob_below_spot, 1)}`);
    const ymax = Math.max(...d.curve.map((c) => c[1]));
    const line = (x, color, dash, name) => ({ x: [x, x], y: [0, ymax], mode: "lines", name, line: { color, dash } });
    const traces = [
      { x: d.curve.map((c) => c[0]), y: d.curve.map((c) => c[1]), mode: "lines", name: "implied density", fill: "tozeroy", line: { color: "#4da3ff" } },
      line(d.spot, "#8a94a6", "dot", `spot ${fmt(d.spot, 2)}`),
      line(d.median, "#ffd166", "solid", `median ${fmt(d.median, 2)}`),
      line(d.mode, "#06d6a0", "dash", `peak ${fmt(d.mode, 2)}`),
    ];
    Plotly.newPlot("implied-chart", traces, {
      paper_bgcolor: "#171b21", plot_bgcolor: "#0c0f13", font: { color: "#e6e9ef" },
      xaxis: { title: `Share price on ${d.expiry}` }, yaxis: { title: "Probability density", showticklabels: false },
      margin: { t: 20, r: 20, b: 50, l: 40 },
    }, { responsive: true, displaylogo: false });
    renderNotes($("implied-explain"), d.explanations);
  } catch (e) {
    $("implied-status").textContent = "Could not read implied price: " + e.message;
  }
}

// ---------- volatility surface diagnostic ----------

function diagParams() {
  const ticker = $("ticker").value.trim().toUpperCase();
  const n = parseInt($("n-exp").value, 10) || 6;
  return { ticker, n };
}

async function fetchDiagnostic() {
  const { ticker, n } = diagParams();
  return api(`/api/diagnostic/${ticker}?n_expiries=${n}`);
}

async function runDiagnostic() {
  const { ticker } = diagParams();
  const out = $("diag-read");
  if (!ticker) return;
  out.textContent = "Running diagnostic for " + ticker + "...";
  try {
    const d = await fetchDiagnostic();
    const s = d.summary;
    const head = document.createElement("p");
    head.textContent = ticker + ": " + s.status + ". " + s.quotes_kept + " quotes, " + s.iv_solved
      + " IVs solved, " + s.used_in_surface + " used in the surface.";
    const checks = document.createElement("p");
    checks.textContent = "Put-call parity violations: " + d.checks.put_call_parity.violation_count
      + ". Butterfly: " + d.checks.butterfly.violation_count
      + ". Calendar: " + d.checks.calendar.violation_count + ".";
    const note = document.createElement("p");
    note.className = "hint";
    note.textContent = "Flags come from the market data (stale, one-sided or wide quotes). "
      + "Download the JSON for the full per-quote detail.";
    out.replaceChildren(head, checks, note);
  } catch (e) {
    out.textContent = "Diagnostic failed: " + e.message;
  }
}

async function downloadDiagnostic() {
  const { ticker } = diagParams();
  const out = $("diag-read");
  if (!ticker) return;
  out.textContent = "Preparing JSON for " + ticker + "...";
  try {
    const d = await fetchDiagnostic();
    const blob = new Blob([JSON.stringify(d, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = ticker + "_vol_diagnostic.json";
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    out.textContent = "Downloaded " + a.download + ".";
  } catch (e) {
    out.textContent = "Download failed: " + e.message;
  }
}

$("btn-diag").addEventListener("click", runDiagnostic);
$("btn-diag-json").addEventListener("click", downloadDiagnostic);
