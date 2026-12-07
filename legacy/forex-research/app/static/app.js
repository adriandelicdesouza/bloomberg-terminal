'use strict';
const COLORS = ['#f5b942','#4aa3ff','#c77dff','#ff7a7a','#7affc9','#ffd27a','#9aa0a6','#ff9fd0'];
const $ = id => document.getElementById(id);
const chart = new CandleChart($('chart'));
let tf = '15m', loading = false, exhausted = false;

function params(extra = {}) {
  return new URLSearchParams({tf, ema: $('ema').value, sma: $('sma').value, ...extra});
}
function linesFrom(d) {
  const out = []; let i = 0;
  for (const [kind, set] of [['EMA', d.ema], ['SMA', d.sma]])
    for (const [n, arr] of Object.entries(set))
      out.push({name: kind + n, color: COLORS[i++ % COLORS.length], width: kind === 'SMA' ? 2 : 1, data: new Map(arr.map(p => [p.time, p.value]))});
  return out;
}
function mergeLines(old, fresh) {
  return fresh.map(f => { const o = old.find(x => x.name === f.name); if (o) { for (const [k, v] of f.data) o.data.set(k, v); return o; } return f; });
}

async function load(reset) {
  if (loading) return; loading = true;
  try {
    const tail = !reset && chart.bars.length > 0;
    const r = await fetch('/api/candles?' + params({limit: tail ? 300 : $('limit').value}));
    if (!r.ok) { $('info').textContent = 'error: ' + (await r.text()); return; }
    const d = await r.json();
    if (!d.candles.length) {
      const m = await (await fetch('/api/meta')).json(), p = m.progress || {};
      chart.message = p.total ? `No data yet. Downloading history: ${p.done}/${p.total} days (${Math.round(100 * p.done / p.total)}%).` : 'No data yet.';
      chart.setData([], []); $('info').textContent = ''; return;
    }
    chart.tf = tf;
    if (!tail) {
      chart.lines = linesFrom(d); chart.bars = d.candles; exhausted = !d.more; chart.resetView(Math.min(150, d.candles.length));
    } else {  // refresh: splice the fresh tail onto what is already loaded
      const t0 = d.candles[0].time, atEnd = chart.to >= chart.bars.length - 1, before = chart.bars.length;
      chart.bars = chart.bars.filter(b => b.time < t0).concat(d.candles);
      chart.lines = mergeLines(chart.lines, linesFrom(d));
      if (atEnd) { const add = chart.bars.length - before; chart.from += add; chart.to += add; }
    }
    chart.setData(chart.bars, chart.lines);
    const last = chart.bars[chart.bars.length - 1];
    $('info').textContent = `${chart.bars.length} bars loaded · last ${chart.fullTime(last.time)} · close ${last.close.toFixed(5)}`;
  } finally { loading = false; }
}
async function loadOlder() {
  if (loading || exhausted || !chart.bars.length) return; loading = true;
  try {
    const r = await fetch('/api/candles?' + params({limit: 2000, before: chart.bars[0].time}));
    if (!r.ok) return;
    const d = await r.json();
    exhausted = !d.more;
    if (!d.candles.length) return;
    chart.bars = d.candles.concat(chart.bars); chart.lines = mergeLines(chart.lines, linesFrom(d));
    chart.from += d.candles.length; chart.to += d.candles.length;
    chart.setData(chart.bars, chart.lines);
  } finally { loading = false; }
}
chart.onNearStart = loadOlder;

const tfBox = $('tfs');
for (const t of ['15m', '1h', '4h', '1d']) {
  const b = document.createElement('button'); b.textContent = t;
  b.onclick = () => { tf = t; render(); load(true); };
  tfBox.appendChild(b);
}
function render() { [...tfBox.children].forEach(b => b.classList.toggle('on', b.textContent === tf)); }
$('apply').onclick = () => load(true);
render(); load(true);
setInterval(() => load(false), 60000);
