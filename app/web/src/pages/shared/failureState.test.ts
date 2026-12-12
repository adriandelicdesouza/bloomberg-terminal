// #598: a failed request shows its own cause. A 401 is not a network failure.
import { describe, expect, it } from "vitest";

import { ApiError } from "../../api/client";
import { failureState } from "./data";

describe("failureState", () => {
  it("shows a 401 as unavailable with its message, not as a network error", () => {
    const s = failureState(new ApiError(401, "no_token", "Unauthorized (HTTP 401)"));
    expect(s.kind).toBe("unavailable");
    expect(JSON.stringify(s)).not.toContain("network");
  });
  it("shows a server error with its status", () => {
    expect(failureState(new ApiError(503, null, "HTTP 503"))).toMatchObject({ kind: "error", status: 503 });
  });
  it("keeps 'network' for a real network failure", () => {
    expect(failureState(new TypeError("Failed to fetch"))).toMatchObject({ kind: "error", status: "network" });
  });
});
