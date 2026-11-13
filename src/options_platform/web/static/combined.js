(() => {
  const $ = (id) => document.getElementById(id);
  const fmt = (x, d = 2) => (x === null || x === undefined || Number.isNaN(x)) ? "n/a"
    : "$" + Number(x).toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d });
  const pct = (x) => (x === null || x === undefined) ? "n/a" : (100 * x).toFixed(1) + "%";

  function card(label, value, note) {
    return `<div class="combo-card"><span>${label}</span><b>${value}</b><small>${note || ""}</small></div>`;
  }

  function renderCards(d) {
    const prod = d.combined.product;
    return [
      card("Spot (market)", fmt(d.spot), `${d.ticker}, option expiry ${d.expiry} (${d.days} days)`),
      card("DCF beliefs, median", fmt(d.dcf.quantiles.p50), `5% to 95%: ${fmt(d.dcf.quantiles.p5)} to ${fmt(d.dcf.quantiles.p95)}`),
      card("Option-implied price at expiry", fmt(d.option.quantiles.p50), `5% to 95%: ${fmt(d.option.quantiles.p5)} to ${fmt(d.option.quantiles.p95)}`),
      card("Chance DCF value is at or above spot", pct(d.dcf.p_at_or_above_market), "under the DCF beliefs"),
      card("Combined median", prod ? fmt(prod.p50) : "no overlap", prod ? `P(above spot) ${pct(prod.p_above_market)}` : "DCF and market do not meet"),
    ].join("");
  }

  function renderChart(d) {
    const c = d.chart, m = d.spot;
    const traces = [
      { x: c.grid, y: c.dcf, name: "DCF beliefs", line: { color: "#5c6370", width: 2 } },
      { x: c.grid, y: c.option, name: "Option market", line: { color: "#3498db", width: 2 } },
      { x: c.grid, y: c.mixture, name: "Mixture 50/50", line: { color: "#9b59b6", width: 1.5, dash: "dot" } },
    ];
    if (c.product) traces.push({ x: c.grid, y: c.product, name: "Combined (product)", line: { color: "#f0a500", width: 3 } });
    const layout = {
      template: "plotly_dark", paper_bgcolor: "#0a0b0d", plot_bgcolor: "#0f1115",
      margin: { t: 20, r: 20, b: 50, l: 50 },
      xaxis: { title: "fair value per share, today's scale ($)" },
      yaxis: { title: "density", showticklabels: false },
      shapes: [{ type: "line", x0: m, x1: m, y0: 0, y1: 1, yref: "paper", line: { color: "#e74c3c", width: 2 } }],
      annotations: [{ x: m, y: 1, yref: "paper", text: `spot ${fmt(m)}`, showarrow: false, yanchor: "bottom", font: { color: "#e74c3c" } }],
      legend: { orientation: "h" },
    };
    Plotly.newPlot("combo-chart", traces, layout, { responsive: true });
  }
  function renderTable(d) {
    const prod = d.combined.product;
    const row = (cells) => `<tr>${cells.map((c) => `<td>${c}</td>`).join("")}</tr>`;
    const body = ["p5", "p50", "p95"].map((p) => row([
      p, fmt(d.dcf.quantiles[p] ?? d.combined.dcf_alone[p]),
      fmt(d.option.quantiles[p]), prod ? fmt(prod[p]) : "n/a",
    ])).join("");
    const warn = d.combined.overlap < 1e-3
      ? `<tr><td colspan="4" class="combo-warn">Small overlap: the DCF and the option market disagree strongly.</td></tr>` : "";
    // Issue #24: an invalid option density (failed mass or negative-share check) is shown as such.
    const invalid = d.option.valid === false
      ? `<tr><td colspan="4" class="combo-warn">Option density INVALID, not a probability distribution: ${(d.option.invalid_reasons || []).join("; ")}.</td></tr>` : "";
    $("c-table").innerHTML =
      "<tr><th></th><th>DCF beliefs</th><th>Option market</th><th>Combined</th></tr>" + body +
      row(["overlap before normalising", d.combined.overlap.toExponential(2), "", ""]) + warn + invalid;
  }

  function renderText(d) {
    $("c-story").textContent = (d.reverse.story || []).join("\n") || "no story computed";
    const h = d.hull;
    $("c-hull").textContent = h
      ? [`${h.dimensions} outputs, ${h.vertices} vertices, ${h.facets} facets, volume ${Number(h.volume).toPrecision(3)}`,
         `${h.evaluations} model runs, ${h.infeasible} infeasible combinations skipped`,
         "bounds: " + Object.entries(h.bounds).map(([k, v]) =>
           `${k} ${Number(v[0]).toPrecision(3)} to ${Number(v[1]).toPrecision(3)}`).join("; ")].join("\n")
      : "no hull (degenerate outputs)";
    $("c-expl").innerHTML = d.explanations.map((e) => `<li>${e}</li>`).join("");
  }

  function render(d) {
    $("c-out").hidden = false;
    $("c-cards").innerHTML = renderCards(d);
    renderChart(d);
    renderTable(d);
    renderText(d);
  }

  // The server answers 202 while the view is computed in the background, and the result once it is ready.
  async function fetchCombined(url) {
    const started = Date.now();
    for (;;) {
      const r = await fetch(url);
      const body = await r.json();
      if (r.status === 202) {
        const secs = Math.round((Date.now() - started) / 1000);
        $("c-status").textContent = `running for ${secs} s (cold runs take about 30 s; it is cached after that)...`;
        if (secs > 300) throw new Error("gave up after 5 minutes");
        await new Promise((resolve) => setTimeout(resolve, 3000));
        continue;
      }
      if (!r.ok) throw new Error(body.detail || r.statusText);
      return body;
    }
  }

  async function run() {
    const ticker = $("c-ticker").value.trim().toUpperCase();
    const expiry = $("c-expiry").value.trim();
    const draws = $("c-draws").value.trim() || "3000";
    $("c-status").textContent = "starting (cold runs take about 30 s: they pull filings and the option chain)...";
    $("c-run").disabled = true;
    try {
      const q = new URLSearchParams({ draws });
      if (expiry) q.set("expiry", expiry);
      const body = await fetchCombined(`/api/combined/${encodeURIComponent(ticker)}?${q}`);
      render(body);
      $("c-status").textContent = `done for ${ticker}`;
    } catch (e) {
      $("c-status").textContent = "error: " + e.message;
    } finally {
      $("c-run").disabled = false;
    }
  }

  $("c-run").addEventListener("click", run);
})();