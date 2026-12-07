'use strict';
/* In-house canvas candlestick chart. No third-party code. */
const MON = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
const pad2 = n => String(n).padStart(2, '0');

function niceTicks(min, max, count) {
  const raw = (max - min) / count;
  const p = Math.pow(10, Math.floor(Math.log10(raw)));
  const f = raw / p;
  const step = (f < 1.5 ? 1 : f < 3.5 ? 2 : f < 7.5 ? 5 : 10) * p;
  const out = [];
  for (let v = Math.ceil(min / step) * step; v <= max; v += step) out.push(v);
  return out;
}

class CandleChart {
  constructor(el) {
    this.el = el;
    this.cv = document.createElement('canvas');
    this.cv.style.cssText = 'display:block;width:100%;height:100%;touch-action:none;cursor:crosshair';
    el.appendChild(this.cv);
    this.ctx = this.cv.getContext('2d');
    this.bars = [];           // {time,open,high,low,close} ascending by time
    this.lines = [];          // {name,color,width,data:Map(time->value)}
    this.tf = '';
    this.message = '';
    this.from = 0; this.to = 120;   // visible fractional bar-index range
    this.mouse = null;
    this.pointers = new Map();
    this.gesture = null;
    this.m = {r: 74, b: 26, t: 8};
    this.onNearStart = null;
    this._raf = 0;
    new ResizeObserver(() => this.draw()).observe(el);
    const cv = this.cv;
    cv.addEventListener('wheel', e => this.onWheel(e), {passive: false});
    cv.addEventListener('pointerdown', e => this.onDown(e));
    cv.addEventListener('pointermove', e => this.onMove(e));
    cv.addEventListener('pointerup', e => this.onUp(e));
    cv.addEventListener('pointercancel', e => this.onUp(e));
    cv.addEventListener('pointerleave', e => { if (e.pointerType === 'mouse') { this.mouse = null; this.draw(); } });
    cv.addEventListener('dblclick', () => { this.resetView(); this.draw(); });
  }
  get w() { return this.el.clientWidth; }
  get h() { return this.el.clientHeight; }
  get plotW() { return Math.max(10, this.w - this.m.r); }
  get plotH() { return Math.max(10, this.h - this.m.b - this.m.t); }
  barW() { return this.plotW / (this.to - this.from); }
  xOf(i) { return (i - this.from + 0.5) * this.barW(); }
  iOf(x) { return x / this.barW() + this.from - 0.5; }

  resetView(count = 150) {
    const n = this.bars.length;
    this.to = n + Math.round(count * 0.08);
    this.from = this.to - count;
  }
  clamp() {
    const n = this.bars.length;
    let span = Math.min(8000, Math.max(8, this.to - this.from));
    if (span !== this.to - this.from) { const c = (this.from + this.to) / 2; this.from = c - span / 2; this.to = c + span / 2; }
    const maxTo = n + span * 0.5, minFrom = -span * 0.5;
    if (this.to > maxTo) { this.from -= this.to - maxTo; this.to = maxTo; }
    if (this.from < minFrom) { this.to += minFrom - this.from; this.from = minFrom; }
  }
  notify() { if (this.onNearStart && this.from < 40 && this.bars.length) this.onNearStart(); }

  onWheel(e) {
    e.preventDefault();
    const dy = e.deltaMode === 1 ? e.deltaY * 33 : e.deltaY;
    const r = this.cv.getBoundingClientRect();
    const a = this.iOf(e.clientX - r.left), f = Math.exp(dy * 0.0015);
    this.from = a - (a - this.from) * f; this.to = a + (this.to - a) * f;
    this.clamp(); this.notify(); this.draw();
  }
  startGesture() {
    const pts = [...this.pointers.values()];
    if (pts.length === 1) this.gesture = {kind: 'drag', x: pts[0].x, from: this.from, to: this.to};
    else if (pts.length >= 2) {
      const r = this.cv.getBoundingClientRect();
      this.gesture = {kind: 'pinch', d: Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y) || 1,
        cx: (pts[0].x + pts[1].x) / 2 - r.left, from: this.from, to: this.to};
    } else this.gesture = null;
  }
  onDown(e) {
    this.cv.setPointerCapture(e.pointerId);
    this.pointers.set(e.pointerId, {x: e.clientX, y: e.clientY});
    this.startGesture();
  }
  onMove(e) {
    const r = this.cv.getBoundingClientRect();
    if (this.pointers.has(e.pointerId)) this.pointers.set(e.pointerId, {x: e.clientX, y: e.clientY});
    this.mouse = {x: e.clientX - r.left, y: e.clientY - r.top};
    const g = this.gesture;
    if (g && g.kind === 'drag') {
      const bw = this.plotW / (g.to - g.from), shift = (e.clientX - g.x) / bw;
      this.from = g.from - shift; this.to = g.to - shift; this.clamp(); this.notify();
    } else if (g && g.kind === 'pinch') {
      const pts = [...this.pointers.values()];
      const d = Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y) || 1, f = g.d / d;
      const a = (g.cx / (this.plotW / (g.to - g.from))) + g.from - 0.5;
      this.from = a - (a - g.from) * f; this.to = a + (g.to - a) * f; this.clamp(); this.notify();
    }
    this.draw();
  }
  onUp(e) {
    this.pointers.delete(e.pointerId);
    if (e.pointerType !== 'mouse') this.mouse = null;
    this.startGesture(); this.draw();
  }

  /* data */
  setData(bars, lines) { this.bars = bars; this.lines = lines; this.draw(); }
  axisLabel(t, prev) {
    const d = new Date(t * 1000), p = prev == null ? null : new Date(prev * 1000);
    const dayChange = !p || d.getUTCDate() !== p.getUTCDate() || d.getUTCMonth() !== p.getUTCMonth();
    if (this.tf === '1d' || dayChange) {
      if (d.getUTCMonth() === 0 && d.getUTCDate() <= 3) return String(d.getUTCFullYear());
      return d.getUTCDate() + ' ' + MON[d.getUTCMonth()];
    }
    return pad2(d.getUTCHours()) + ':' + pad2(d.getUTCMinutes());
  }
  fullTime(t) {
    const d = new Date(t * 1000);
    return `${d.getUTCDate()} ${MON[d.getUTCMonth()]} ${d.getUTCFullYear()} ${pad2(d.getUTCHours())}:${pad2(d.getUTCMinutes())} UTC`;
  }

  draw() { if (this._raf) return; this._raf = requestAnimationFrame(() => { this._raf = 0; this._draw(); }); }
  _draw() {
    const dpr = window.devicePixelRatio || 1, W = this.w, H = this.h;
    if (!W || !H) return;
    if (this.cv.width !== Math.round(W * dpr) || this.cv.height !== Math.round(H * dpr)) {
      this.cv.width = Math.round(W * dpr); this.cv.height = Math.round(H * dpr);
    }
    const c = this.ctx;
    c.setTransform(dpr, 0, 0, dpr, 0, 0);
    c.fillStyle = '#111'; c.fillRect(0, 0, W, H);
    const bars = this.bars, n = bars.length;
    c.font = '11px system-ui, sans-serif';
    if (!n) {
      c.fillStyle = '#9aa0a6'; c.textAlign = 'center'; c.fillText(this.message || 'No data', W / 2, H / 2);
      c.textAlign = 'left'; return;
    }
    const bw = this.barW(), pw = this.plotW, top = this.m.t, ph = this.plotH;
    const lo = Math.max(0, Math.floor(this.from)), hi = Math.min(n - 1, Math.ceil(this.to));
    let mn = Infinity, mx = -Infinity;
    for (let i = lo; i <= hi; i++) { const b = bars[i]; if (b.low < mn) mn = b.low; if (b.high > mx) mx = b.high; }
    for (const L of this.lines) for (let i = lo; i <= hi; i++) {
      const v = L.data.get(bars[i].time); if (v != null) { if (v < mn) mn = v; if (v > mx) mx = v; }
    }
    if (!isFinite(mn)) { mn = 0; mx = 1; }
    const padv = (mx - mn) * 0.08 || Math.abs(mn) * 0.001 || 0.001; mn -= padv; mx += padv;
    const y = v => top + (mx - v) / (mx - mn) * ph;
    const px = v => Math.round(v) + 0.5;

    // grid + price axis
    c.strokeStyle = '#1e1e1e'; c.fillStyle = '#9aa0a6'; c.lineWidth = 1; c.textAlign = 'left';
    for (const v of niceTicks(mn, mx, Math.max(3, Math.floor(ph / 60)))) {
      const yy = px(y(v)); c.beginPath(); c.moveTo(0, yy); c.lineTo(pw, yy); c.stroke();
      c.fillText(v.toFixed(5), pw + 6, yy + 4);
    }
    // time axis
    let lastX = -1e9, prevT = null;
    for (let i = lo; i <= hi; i++) {
      const x = this.xOf(i);
      if (x < 0 || x > pw) continue;
      if (x - lastX >= 90) {
        c.strokeStyle = '#1e1e1e'; c.beginPath(); c.moveTo(px(x), top); c.lineTo(px(x), top + ph); c.stroke();
        c.fillStyle = '#9aa0a6'; c.textAlign = 'center';
        c.fillText(this.axisLabel(bars[i].time, prevT), x, top + ph + 16);
        lastX = x; prevT = bars[i].time;
      }
    }
    c.textAlign = 'left';

    // plot area
    c.save(); c.beginPath(); c.rect(0, top, pw, ph); c.clip();
    const up = '#26a69a', dn = '#ef5350', bodyW = Math.max(1, Math.floor(bw * 0.7));
    for (let i = lo; i <= hi; i++) {
      const b = bars[i], x = this.xOf(i), col = b.close >= b.open ? up : dn;
      c.strokeStyle = col; c.fillStyle = col;
      c.beginPath(); c.moveTo(px(x), y(b.high)); c.lineTo(px(x), y(b.low)); c.stroke();
      if (bw >= 3) {
        const yo = y(b.open), yc = y(b.close);
        c.fillRect(Math.round(x - bodyW / 2), Math.min(yo, yc), bodyW, Math.max(1, Math.abs(yc - yo)));
      }
    }
    for (const L of this.lines) {
      c.strokeStyle = L.color; c.lineWidth = L.width || 1; c.beginPath();
      let pen = false;
      for (let i = Math.max(0, lo - 1); i <= Math.min(n - 1, hi + 1); i++) {
        const v = L.data.get(bars[i].time);
        if (v == null) { pen = false; continue; }
        const x = this.xOf(i), yy = y(v);
        if (pen) c.lineTo(x, yy); else { c.moveTo(x, yy); pen = true; }
      }
      c.stroke();
    }
    c.lineWidth = 1;
    // last price line
    const last = bars[n - 1], lcol = last.close >= last.open ? up : dn, ly = px(y(last.close));
    c.strokeStyle = lcol; c.setLineDash([3, 3]); c.beginPath(); c.moveTo(0, ly); c.lineTo(pw, ly); c.stroke(); c.setLineDash([]);
    c.restore();
    c.fillStyle = lcol; c.fillRect(pw, ly - 8, this.m.r, 16);
    c.fillStyle = '#111'; c.fillText(last.close.toFixed(5), pw + 6, ly + 4);

    // crosshair + legend
    let idx = n - 1;
    const mo = this.mouse;
    if (mo && mo.x >= 0 && mo.x <= pw && mo.y >= top && mo.y <= top + ph) {
      idx = Math.min(n - 1, Math.max(0, Math.round(this.iOf(mo.x))));
      const cx = px(this.xOf(idx));
      c.strokeStyle = '#555'; c.setLineDash([4, 4]);
      c.beginPath(); c.moveTo(cx, top); c.lineTo(cx, top + ph); c.moveTo(0, px(mo.y)); c.lineTo(pw, px(mo.y)); c.stroke(); c.setLineDash([]);
      const pv = mx - (mo.y - top) / ph * (mx - mn);
      c.fillStyle = '#333'; c.fillRect(pw, mo.y - 8, this.m.r, 16);
      c.fillStyle = '#ddd'; c.fillText(pv.toFixed(5), pw + 6, mo.y + 4);
      const label = this.fullTime(bars[idx].time), tw = c.measureText(label).width + 12;
      const tx = Math.min(Math.max(cx - tw / 2, 0), pw - tw);
      c.fillStyle = '#333'; c.fillRect(tx, top + ph + 2, tw, 18);
      c.fillStyle = '#ddd'; c.fillText(label, tx + 6, top + ph + 15);
    }
    const b = bars[idx], chg = b.close - b.open, col = chg >= 0 ? up : dn;
    c.fillStyle = '#ddd'; c.fillText(`EUR/USD · ${this.tf}   ${this.fullTime(b.time)}`, 8, 18);
    let lx = 8;
    for (const [lab, v] of [['O', b.open], ['H', b.high], ['L', b.low], ['C', b.close]]) {
      const s = `${lab} ${v.toFixed(5)}`; c.fillStyle = col; c.fillText(s, lx, 34); lx += c.measureText(s).width + 12;
    }
    c.fillStyle = col; c.fillText(`${chg >= 0 ? '+' : ''}${(chg * 10000).toFixed(1)} pips`, lx, 34);
    lx = 8;
    for (const L of this.lines) {
      const v = L.data.get(b.time); if (v == null) continue;
      const s = `${L.name} ${v.toFixed(5)}`; c.fillStyle = L.color; c.fillText(s, lx, 50); lx += c.measureText(s).width + 12;
    }
  }
}
