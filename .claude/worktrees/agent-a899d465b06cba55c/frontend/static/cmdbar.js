// Command bar: press "/" anywhere, type a page or "TICKER [PAGE]", Enter. "?" lists the commands.
(() => {
const $ = (id) => document.getElementById(id);
const PAGES = { MKT: 'market', MARKET: 'market', STK: 'stock', STOCK: 'stock', MACRO: 'macro', ECO: 'macro', PORT: 'portfolio',
  PF: 'portfolio', NEWS: 'news', N: 'news', VAL: 'dcf', SIG: 'dcf', SIGNALS: 'dcf', ALRT: 'alerts', ALERT: 'alerts', ALERTS: 'alerts' };
const HELP = [['AAPL', 'stock detail for a ticker'], ['AAPL ENG', 'valuation engine (distribution, reverse DCF, audit)'],
  ['AAPL DCF', 'classic DCF page'], ['AAPL NEWS', 'news search for the ticker'], ['AAPL ALRT', 'new price alert for the ticker'],
  ['SIG', 'confluence signals'], ['MKT  STK  MACRO  PORT  NEWS  VAL  ALRT', 'go to a page'], ['/', 'focus this bar (Esc leaves it)']];
const TICKER = /^[A-Z0-9^][A-Z0-9.\-=^]{0,14}$/;
function go(page) { if (typeof window.showPage === 'function') window.showPage(page); }
function say(msg, bad) { const s = $('cmd-msg'); if (s) { s.textContent = msg; s.style.color = bad ? 'var(--red)' : ''; } }
function help(show) {
  let box = $('cmd-help');
  if (!show) { if (box) box.hidden = true; return; }
  if (!box) {
    box = document.createElement('div'); box.id = 'cmd-help'; box.setAttribute('role', 'dialog'); box.setAttribute('aria-label', 'Commands');
    box.innerHTML = '<b>Commands</b><dl>' + HELP.map(([c, d]) => `<dt>${c}</dt><dd>${d}</dd>`).join('') + '</dl><small>Esc to close</small>';
    document.body.appendChild(box);
  }
  box.hidden = false;
}
function run(raw) {
  const parts = raw.trim().toUpperCase().split(/\s+/).filter(Boolean);
  help(false);
  if (!parts.length) return;
  if (parts[0] === '?' || parts[0] === 'HELP') { help(true); return; }
  if (parts.length === 1 && PAGES[parts[0]]) {
    go(PAGES[parts[0]]);
    if (parts[0].startsWith('SIG') && window.dcfView) window.dcfView('signals');
    say(''); return;
  }
  const [tk, verb = 'STK'] = parts;
  if (!TICKER.test(tk)) { say(`not a ticker or command: ${tk} (type ? for help)`, true); return; }
  if (verb === 'ENG' || verb === 'VAL') {
    go('dcf'); window.dcfView && window.dcfView('engine');
    setTimeout(() => { if ($('eng-ticker')) { $('eng-ticker').value = tk; $('eng-load').click(); } }, 50);
  } else if (verb === 'DCF') {
    go('dcf'); window.dcfView && window.dcfView('classic');
    if ($('dcf-ticker-input')) { $('dcf-ticker-input').value = tk; window.loadDCF && window.loadDCF(); }
  } else if (verb === 'NEWS' || verb === 'N') {
    go('news'); if ($('news-search-input')) { $('news-search-input').value = tk; window.searchNews && window.searchNews(); }
  } else if (verb === 'ALRT' || verb === 'ALERT') {
    go('alerts'); if ($('a-ticker')) { $('a-ticker').value = tk; $('a-threshold') && $('a-threshold').focus(); }
  } else {
    go('stock'); if ($('stock-search-input')) { $('stock-search-input').value = tk; window.lookupStock && window.lookupStock(); }
  }
  say('');
}
document.addEventListener('DOMContentLoaded', () => {
  const input = $('cmd');
  if (!input) return;
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); run(input.value); input.value = ''; }
    if (e.key === 'Escape') { input.value = ''; help(false); input.blur(); }
  });
  document.addEventListener('keydown', (e) => {
    const t = e.target, typing = t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName));
    if (e.key === '/' && !typing && !e.ctrlKey && !e.metaKey && !e.altKey) { e.preventDefault(); input.focus(); }
    if (e.key === 'Escape') help(false);
  });
});
})();
