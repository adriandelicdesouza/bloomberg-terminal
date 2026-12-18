import { describe, expect, it } from "vitest";

import { PRESET_ACCENTS } from "../../theme/presets";
import { applyPrefs, DEFAULT_PREFS, normalizePrefs } from "./prefs";

const hex = (body: string) => `#${body}`;

describe("normalizePrefs", () => {
  it("returns defaults for junk", () => {
    expect(normalizePrefs(null)).toEqual(DEFAULT_PREFS);
    expect(normalizePrefs("x")).toEqual(DEFAULT_PREFS);
    expect(normalizePrefs({ timeZone: "Mars/Base", refreshSeconds: 7, accentPreset: "neon", colors: { bg: "red" }, layout: { density: "huge" } })).toEqual(DEFAULT_PREFS);
  });
  it("drops the retired Display header and text colours, so no hidden colour keeps applying", () => {
    const p = normalizePrefs({ headerColor: hex("112233"), textColor: hex("445566") });
    expect(p).not.toHaveProperty("headerColor");
    expect(p).not.toHaveProperty("textColor");
    expect(p).toEqual(DEFAULT_PREFS);
  });
  it("keeps valid values", () => {
    const p = normalizePrefs({
      timeZone: "UTC",
      numberLocale: "de-CH",
      baseCurrency: "USD",
      refreshSeconds: 0,
      theme: "light",
      accentPreset: "custom",
      colors: { accent: hex("12abef"), bg: hex("101010"), text: hex("eeeeee"), up: hex("00ff00"), down: hex("ff0000") },
      layout: { density: "compact", fontSize: "lg", panelGap: "wide", panelColumns: "2" },
    });
    expect(p).toEqual({
      timeZone: "UTC",
      numberLocale: "de-CH",
      baseCurrency: "USD",
      refreshSeconds: 0,
      theme: "light",
      accentPreset: "custom",
      colors: { accent: hex("12ABEF"), bg: hex("101010"), text: hex("EEEEEE"), up: hex("00FF00"), down: hex("FF0000") },
      layout: { density: "compact", fontSize: "lg", panelGap: "wide", panelColumns: "2" },
    });
  });
});

describe("applyPrefs", () => {
  it("applies theme, layout attributes, and color overrides to documentElement", () => {
    const props = new Map<string, string>();
    const dataset: Record<string, string> = {};
    const prevDoc = globalThis.document;
    (globalThis as unknown as { document: unknown }).document = {
      documentElement: {
        dataset,
        style: {
          setProperty: (k: string, v: string) => props.set(k, v),
          removeProperty: (k: string) => props.delete(k),
        },
      },
    };
    try {
      const p = normalizePrefs({
        theme: "light",
        accentPreset: "green",
        colors: { bg: hex("112233") },
        layout: { density: "compact", fontSize: "lg", panelGap: "wide", panelColumns: "2" },
      });
      applyPrefs(p);
      expect(dataset.theme).toBe("light");
      expect(dataset.density).toBe("compact");
      expect(dataset.fontSize).toBe("lg");
      expect(dataset.panelColumns).toBe("2");
      expect(props.get("--layout-panel-gap")).toBe("16px");
      expect(props.get("--bg-panel-header")).toBe(PRESET_ACCENTS.green);
      expect(props.get("--bg-base")).toBe(hex("112233"));

      applyPrefs(DEFAULT_PREFS);
      expect(props.has("--bg-panel-header")).toBe(false);
      expect(props.has("--bg-base")).toBe(false);
    } finally {
      (globalThis as unknown as { document: unknown }).document = prevDoc;
    }
  });
});
