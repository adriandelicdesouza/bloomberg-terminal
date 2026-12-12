import { describe, expect, it } from "vitest";

import { DEFAULT_PREFS, normalizePrefs } from "./prefs";

describe("normalizePrefs", () => {
  it("returns defaults for junk", () => {
    expect(normalizePrefs(null)).toEqual(DEFAULT_PREFS);
    expect(normalizePrefs("x")).toEqual(DEFAULT_PREFS);
    expect(normalizePrefs({ timeZone: "Mars/Base", refreshSeconds: 7 })).toEqual(DEFAULT_PREFS);
  });
  it("keeps valid values", () => {
    const p = normalizePrefs({ timeZone: "UTC", numberLocale: "de-CH", baseCurrency: "USD", refreshSeconds: 0, theme: "light" });
    expect(p).toEqual({ timeZone: "UTC", numberLocale: "de-CH", baseCurrency: "USD", refreshSeconds: 0, theme: "light" });
  });
});
