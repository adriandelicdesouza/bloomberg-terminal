// The one fetch wrapper for the API (state-and-data.md, "Writes").
// - Adds X-Terminal-Token to non-GET, same-origin /api/* calls, and only when a token is stored.
// - Adds an Idempotency-Key to every write, so a double click books once.
// - On 401 {detail: {code: "auth_required"}} it reports read-only mode. It never prompts (no window.prompt).
export const TOKEN_KEY = "term.token";

export const READ_ONLY_MESSAGE = "Read only: set the write token with 96 (Settings)";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string | null,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export interface ClientOptions {
  /** Base for relative URLs and the same-origin test. Defaults to the page origin. */
  origin?: string;
  /** Token store. Defaults to localStorage (`term.token`). */
  readToken?: () => string | null;
  /** Idempotency key generator. Defaults to crypto.randomUUID. */
  newKey?: () => string;
  fetchImpl?: typeof fetch;
}

function defaultOrigin(): string {
  return typeof location !== "undefined" ? location.origin : "http://localhost";
}

function defaultReadToken(): string | null {
  try {
    return typeof localStorage === "undefined" ? null : localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

function defaultNewKey(): string {
  return crypto.randomUUID();
}

/** True when `url` is a same-origin /api/ path (relative or absolute). */
export function isSameOriginApi(url: string, origin: string): boolean {
  const u = new URL(url, origin);
  return u.origin === new URL(origin).origin && u.pathname.startsWith("/api/");
}

/** Request with the token, idempotency key and auth handling. Returns the Response for ok statuses. */
export async function apiFetch(url: string, init: RequestInit & { idempotencyKey?: string } = {}, opts: ClientOptions = {}): Promise<Response> {
  const origin = opts.origin ?? defaultOrigin();
  const doFetch = opts.fetchImpl ?? fetch;
  const method = (init.method ?? "GET").toUpperCase();
  const headers = new Headers(init.headers);
  const write = method !== "GET" && method !== "HEAD";
  if (write) {
    headers.set("Idempotency-Key", init.idempotencyKey ?? (opts.newKey ?? defaultNewKey)());
    const token = (opts.readToken ?? defaultReadToken)();
    if (token && isSameOriginApi(url, origin)) headers.set("X-Terminal-Token", token);
  }
  const rest: RequestInit & { idempotencyKey?: string } = { ...init };
  delete rest.idempotencyKey;
  const res = await doFetch(url, { ...rest, headers });
  if (res.status === 401) {
    const code = await authCode(res);
    if (code === "auth_required") throw new ApiError(401, code, READ_ONLY_MESSAGE);
    throw new ApiError(401, code, `Unauthorized (HTTP 401)`);
  }
  return res;
}

async function authCode(res: Response): Promise<string | null> {
  try {
    const body = (await res.clone().json()) as { detail?: { code?: string } };
    return body.detail?.code ?? null;
  } catch {
    return null;
  }
}

/** GET a JSON body. Throws ApiError on a non-ok status. */
export async function getJson<T>(url: string, opts: ClientOptions = {}): Promise<T> {
  const res = await apiFetch(url, { method: "GET" }, opts);
  if (!res.ok) throw new ApiError(res.status, null, `HTTP ${res.status}`);
  return (await res.json()) as T;
}
