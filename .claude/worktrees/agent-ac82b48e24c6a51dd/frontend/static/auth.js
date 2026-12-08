// Write token for state-changing API calls (#25). From the LAN or Tailscale no token is needed. Through the
// public hostname the server answers 401 auth_required; this asks once for the token, keeps it in this browser,
// and retries the request.
(() => {
  if (window.__termAuth) return;
  window.__termAuth = true;
  const KEY = 'term.token';
  const get = () => { try { return localStorage.getItem(KEY) || ''; } catch (e) { return ''; } };
  const set = (t) => { try { t ? localStorage.setItem(KEY, t) : localStorage.removeItem(KEY); } catch (e) { /* private mode */ } };
  const orig = window.fetch.bind(window);
  const sameOriginWrite = (input, init) => {
    const url = new URL(typeof input === 'string' ? input : input.url, location.href);
    const method = ((init && init.method) || (typeof input !== 'string' && input.method) || 'GET').toUpperCase();
    return url.origin === location.origin && url.pathname.startsWith('/api/') && !['GET', 'HEAD', 'OPTIONS'].includes(method);
  };
  const withToken = (init, tok) => {
    const h = new Headers((init && init.headers) || {});
    if (tok) h.set('X-Terminal-Token', tok);
    return { ...(init || {}), headers: h };
  };
  window.fetch = async (input, init) => {
    if (!sameOriginWrite(input, init)) return orig(input, init);
    let res = await orig(input, withToken(init, get()));
    if (res.status !== 401) return res;
    let body = null;
    try { body = await res.clone().json(); } catch (e) { return res; }
    const d = body && body.detail;
    if (!d || d.code !== 'auth_required' || d.reason === 'no_token_configured') return res;
    const tok = window.prompt((d.reason === 'bad_token' ? 'That token was not accepted. ' : '') +
      'Changes from outside the local network need the terminal write token (TERMINAL_API_TOKEN or data/api_token on the server):');
    if (!tok) return res;
    set(tok.trim());
    res = await orig(input, withToken(init, tok.trim()));
    if (res.status === 401) set('');
    return res;
  };
})();
