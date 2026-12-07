import { describe, expect, it } from "vitest";

import { ApiError } from "../../api/client";
import { asVal, failureState, missingVal, queryState } from "./data";

describe("shared page data", () => {
  it("maps failures to the design-system panel states", () => {
    expect(failureState(new ApiError(500, null, "HTTP 500"))).toEqual({ kind: "error", status: 500, retryInS: 60 });
    expect(failureState(new ApiError(404, null, "HTTP 404"))).toEqual({ kind: "unavailable", reason: "API route not available yet", source: "API" });
    expect(failureState(new ApiError(401, null, "Unauthorized (HTTP 401)"))).toEqual({ kind: "unavailable", reason: "Unauthorized (HTTP 401)", source: "API" });
  });

  it("is loading until data arrives, then default", () => {
    expect(queryState({ isPending: true, isError: false, error: null, data: undefined })).toEqual({ kind: "loading" });
    expect(queryState({ isPending: false, isError: false, error: null, data: {} })).toEqual({ kind: "default" });
  });

  it("wraps plain text as ok and missing decimals as unavailable", () => {
    expect(asVal("EQUITY")).toEqual({ status: "ok", value: "EQUITY", source: "API", as_of: "" });
    expect(missingVal("no target set")).toEqual({ status: "unavailable", reason: "no target set" });
  });
});
