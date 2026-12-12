// Display-only technical overlays for GP. They are drawn from stored closes and carry no authoritative value
// (the charts format and plot; Python owns financial maths). A series is aligned with its input: "" = warm-up, no value.
export type Series = string[];

const fmt = (n: number): string => (Number.isFinite(n) ? n.toFixed(4) : "");

export function sma(closes: number[], n: number): Series {
  return closes.map((_, i) => (i + 1 < n ? "" : fmt(closes.slice(i + 1 - n, i + 1).reduce((a, b) => a + b, 0) / n)));
}

export function ema(closes: number[], n: number): Series {
  const k = 2 / (n + 1);
  const out: Series = [];
  let prev: number | undefined;
  closes.forEach((c, i) => {
    if (i + 1 < n) return out.push("");
    prev = prev === undefined ? closes.slice(0, n).reduce((a, b) => a + b, 0) / n : c * k + prev * (1 - k);
    out.push(fmt(prev));
  });
  return out;
}

export function bollinger(closes: number[], n = 20, mult = 2): { mid: Series; upper: Series; lower: Series } {
  const mid: Series = [];
  const upper: Series = [];
  const lower: Series = [];
  closes.forEach((_, i) => {
    if (i + 1 < n) {
      mid.push("");
      upper.push("");
      lower.push("");
      return;
    }
    const w = closes.slice(i + 1 - n, i + 1);
    const m = w.reduce((a, b) => a + b, 0) / n;
    const sd = Math.sqrt(w.reduce((a, b) => a + (b - m) ** 2, 0) / n);
    mid.push(fmt(m));
    upper.push(fmt(m + mult * sd));
    lower.push(fmt(m - mult * sd));
  });
  return { mid, upper, lower };
}

/** Wilder RSI. */
export function rsi(closes: number[], n = 14): Series {
  const out: Series = closes.map(() => "");
  if (closes.length <= n) return out;
  let gain = 0;
  let loss = 0;
  for (let i = 1; i <= n; i++) {
    const cur = closes[i];
    const prev = closes[i - 1];
    if (cur === undefined || prev === undefined) continue;
    const d = cur - prev;
    if (d >= 0) gain += d;
    else loss -= d;
  }
  gain /= n;
  loss /= n;
  const val = () => (loss === 0 ? 100 : 100 - 100 / (1 + gain / loss));
  out[n] = fmt(val());
  for (let i = n + 1; i < closes.length; i++) {
    const cur = closes[i];
    const prev = closes[i - 1];
    if (cur === undefined || prev === undefined) continue;
    const d = cur - prev;
    gain = (gain * (n - 1) + Math.max(d, 0)) / n;
    loss = (loss * (n - 1) + Math.max(-d, 0)) / n;
    out[i] = fmt(val());
  }
  return out;
}

export function macd(closes: number[], fast = 12, slow = 26, signal = 9): { macd: Series; signal: Series } {
  const f = ema(closes, fast);
  const s = ema(closes, slow);
  const line = closes.map((_, i) => (f[i] === "" || s[i] === "" ? NaN : Number(f[i]) - Number(s[i])));
  const first = line.findIndex((v) => !Number.isNaN(v));
  const sig: Series = closes.map(() => "");
  if (first >= 0) ema(line.slice(first), signal).forEach((v, j) => (sig[first + j] = v));
  return { macd: line.map(fmt), signal: sig };
}

/** Builds overlay and oscillator line series from [date, close] pairs so pages do no numeric conversion. */
export function buildIndicatorSeries(base: [string, string][], indicators: readonly string[]) {
  const closes = base.map(([, c]) => Number(c));
  const on = (k: string) => indicators.includes(k);
  const toLine = (name: string, s: Series, colourToken: "chart.s2" | "chart.s3" | "chart.s1", style?: "dashed") => ({
    name,
    colourToken,
    style,
    points: base.map(([d], i) => [d, s[i] ?? ""] as [string, string]),
  });
  const dropBlank = (l: ReturnType<typeof toLine>) => ({ ...l, points: l.points.filter(([, v]) => v !== "") });
  const overlays = [
    ...(on("sma20") ? [toLine("SMA 20", sma(closes, 20), "chart.s3")] : []),
    ...(on("sma50") ? [toLine("SMA 50", sma(closes, 50), "chart.s2")] : []),
    ...(on("ema20") ? [toLine("EMA 20", ema(closes, 20), "chart.s1")] : []),
    ...(on("bb")
      ? (() => {
          const b = bollinger(closes);
          return [toLine("BB upper", b.upper, "chart.s3", "dashed"), toLine("BB mid", b.mid, "chart.s3"), toLine("BB lower", b.lower, "chart.s3", "dashed")];
        })()
      : []),
  ];
  const lowerLines = [
    ...(on("rsi") ? [dropBlank(toLine("RSI 14", rsi(closes), "chart.s1"))] : []),
    ...(on("macd")
      ? (() => {
          const m = macd(closes);
          return [dropBlank(toLine("MACD", m.macd, "chart.s3")), dropBlank(toLine("Signal", m.signal, "chart.s1"))];
        })()
      : []),
  ];
  return { overlays, lowerLines };
}

/** Rebases two series to 100 at the first date both share, so a benchmark/peer compares on one scale. */
export function rebase(a: [string, string][], b: [string, string][]): { a: [string, string][]; b: [string, string][] } {
  const bm = new Map(b);
  const first = a.find(([d, v]) => bm.has(d) && Number(v) !== 0 && Number(bm.get(d)) !== 0);
  if (!first) return { a: [], b: [] };
  const a0 = Number(first[1]);
  const b0 = Number(bm.get(first[0]));
  const from = first[0];
  return {
    a: a.filter(([d]) => d >= from).map(([d, v]) => [d, fmt((Number(v) / a0) * 100)]),
    b: b.filter(([d]) => d >= from).map(([d, v]) => [d, fmt((Number(v) / b0) * 100)]),
  };
}
