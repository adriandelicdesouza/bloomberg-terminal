import { describe, expect, it } from "vitest";

import { ApiError, apiFetch, isSameOriginApi, READ_ONLY_MESSAGE } from "./client";

const ORIGIN = "https://terminal.test";
const token = "t0k3n-secret";

function recorder(status = 200, body: unknown = {}) {
  const calls: { url: string; init: RequestInit }[] = [];
  const fetchImpl = (async (url: string, init: RequestInit) => {
    calls.push({ url, init });
    return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  }) as typeof fetch;
  return { calls, fetchImpl };
}

const opts = (fetchImpl: typeof fetch, stored: string | null = token) => ({
  origin: ORIGIN,
  readToken: () => stored,
  newKey: () => "key-1",
  fetchImpl,
});

describe("isSameOriginApi", () => {
  it.each([
    ["/api/trades", true],
    ["https://terminal.test/api/trades", true],
    ["https://evil.test/api/trades", false],
    ["https://terminal.test:8443/api/trades", false],
    ["/static/app.js", false],
    ["/apix/trades", false],
  ])("%s -> %s", (url, expected) => {
    expect(isSameOriginApi(url, ORIGIN)).toBe(expected);
  });
});

describe("token and idempotency", () => {
  it("sends the token on a same-origin POST to /api/", async () => {
    const r = recorder();
    await apiFetch("/api/trades", { method: "POST", body: "{}" }, opts(r.fetchImpl));
    const h = new Headers(r.calls[0]?.init.headers);
    expect(h.get("X-Terminal-Token")).toBe(token);
    expect(h.get("Idempotency-Key")).toBe("key-1");
  });
  it("never sends the token on a GET", async () => {
    const r = recorder();
    await apiFetch("/api/trades", { method: "GET" }, opts(r.fetchImpl));
    expect(new Headers(r.calls[0]?.init.headers).get("X-Terminal-Token")).toBeNull();
    expect(new Headers(r.calls[0]?.init.headers).get("Idempotency-Key")).toBeNull();
  });
  it("never sends the token to another origin", async () => {
    const r = recorder();
    await apiFetch("https://evil.test/api/trades", { method: "POST" }, opts(r.fetchImpl));
    expect(new Headers(r.calls[0]?.init.headers).get("X-Terminal-Token")).toBeNull();
    expect(new Headers(r.calls[0]?.init.headers).get("Idempotency-Key")).toBe("key-1");
  });
  it("sends no token header when none is stored", async () => {
    const r = recorder();
    await apiFetch("/api/trades", { method: "POST" }, opts(r.fetchImpl, null));
    expect(new Headers(r.calls[0]?.init.headers).get("X-Terminal-Token")).toBeNull();
  });
  it("keeps a caller-supplied idempotency key and strips it from the request", async () => {
    const r = recorder();
    await apiFetch("/api/trades", { method: "POST", idempotencyKey: "form-7" }, opts(r.fetchImpl));
    expect(new Headers(r.calls[0]?.init.headers).get("Idempotency-Key")).toBe("form-7");
    expect((r.calls[0]?.init as RequestInit & { idempotencyKey?: string }).idempotencyKey).toBeUndefined();
  });
});

describe("401 handling", () => {
  it("maps auth_required to read-only mode without prompting", async () => {
    const r = recorder(401, { detail: { code: "auth_required" } });
    const err = await apiFetch("/api/trades", { method: "POST" }, opts(r.fetchImpl)).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).code).toBe("auth_required");
    expect((err as ApiError).message).toBe(READ_ONLY_MESSAGE);
  });
  it("reports other 401 bodies as unauthorized without the read-only text", async () => {
    const r = recorder(401, { detail: "nope" });
    const err = (await apiFetch("/api/trades", { method: "POST" }, opts(r.fetchImpl)).catch((e: unknown) => e)) as ApiError;
    expect(err.code).toBeNull();
    expect(err.message).toBe("Unauthorized (HTTP 401)");
  });
});
