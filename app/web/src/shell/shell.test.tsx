import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { registerAll } from "../codes/codes";
import { Registry } from "../codes/registry";
import { resolve } from "../codes/resolve";
import { path, type RouteCtx } from "../codes/route";
import { HistoryModel, MAX_ENTRIES } from "./history";
import { FunctionTabs, securityTabs, StatusBar } from "./parts";
import { Shell } from "./Shell";
import { addRecall, recallAt } from "./store";
import { parseUrl } from "./urlparse";

const reg = new Registry();
registerAll(reg);
const sec = (s: string, func = "VAL", sub?: string, query = ""): RouteCtx => ({ kind: "security", sec: s, func, sub, query });
const glob = (code: string): RouteCtx => ({ kind: "global", code, query: "" });

describe("URL parsing", () => {
  it.each([
    ["/", "", "/PORT", true, undefined],
    ["/PORT", "", "/PORT", false, undefined],
    ["/GIS", "", "/GEO", true, undefined],
    ["/ECO/CPIAUCSL", "", "/ECO/CPIAUCSL", false, undefined],
    ["/AAPL/VAL", "", "/AAPL/VAL", false, undefined],
    ["/AAPL", "", "/AAPL/VAL", true, undefined],
    ["/AAPL/SURF/3.2", "?axis=delta", "/AAPL/SURF/3.2", false, undefined],
    ["/SHOP%20CN/VAL", "", "/SHOP%20CN/VAL", false, undefined],
    ["/FX%20US/VAL", "", "/FX%20US/VAL", false, undefined],
    ["/AAPL/NOPE", "", "/HELP", true, "Unknown page /AAPL/NOPE (type HELP)"],
    ["/AAPL/SURF/9.9", "", "/HELP", true, "Unknown page /AAPL/SURF/9.9 (type HELP)"],
    ["/$$$", "", "/HELP", true, "Unknown page /$$$ (type HELP)"],
  ])("%s%s", (p, q, out, redirect, message) => {
    const r = parseUrl(p, q, reg);
    expect(path(r.route)).toBe(out);
    expect(!!r.redirect).toBe(redirect);
    expect(r.message).toBe(message);
  });
  it("deep link keeps the view query", () => {
    expect(parseUrl("/AAPL/SURF/3.2", "?axis=delta", reg).route.query).toBe("axis=delta");
  });
});

describe("history", () => {
  it("push, no duplicate, replace on toggle, back at index 0", () => {
    const h = new HistoryModel();
    expect(h.init(glob("PORT"))).toEqual({ op: "replace", url: "/PORT", idx: 0 });
    expect(h.back()).toEqual({ op: "message", message: "Nothing to go back to" });
    expect(h.navigate(sec("AAPL"))).toEqual({ op: "push", url: "/AAPL/VAL", idx: 1 });
    expect(h.navigate(sec("AAPL"))).toEqual({ op: "none" });
    expect(h.navigate(sec("AAPL", "SURF", "3.2"))).toMatchObject({ op: "push", idx: 2 });
    expect(h.toggle("axis=delta")).toEqual({ op: "replace", url: "/AAPL/SURF/3.2?axis=delta", idx: 2 });
    expect(h.stack).toHaveLength(3);
    expect(h.back()).toEqual({ op: "back" });
  });
  it("browser back and forward follow state.idx; new navigation truncates forward", () => {
    const h = new HistoryModel();
    h.init(glob("PORT"));
    h.navigate(sec("AAPL"));
    h.navigate(glob("FX"));
    h.pop(1, sec("AAPL"));
    expect(h.current?.label).toBe("AAPL VAL");
    h.pop(2, glob("FX"));
    expect(h.current?.label).toBe("FX");
    h.pop(0, glob("PORT"));
    h.navigate(glob("WIRP"));
    expect(h.stack.map((e) => e.label)).toEqual(["PORT", "WIRP"]);
  });
  it("reload/unknown entry starts a new stack at that entry", () => {
    const h = new HistoryModel();
    h.init(glob("PORT"));
    h.pop(7, sec("AAPL", "SURF", "3.2", "axis=delta"));
    expect(h.stack).toHaveLength(1);
    expect(h.current?.route.query).toBe("axis=delta");
    expect(h.back()).toEqual({ op: "message", message: "Nothing to go back to" });
  });
  it("max 50 entries and breadcrumb of last five plus current", () => {
    const h = new HistoryModel();
    h.init(glob("PORT"));
    for (let i = 0; i < 60; i++) h.navigate(sec(`T${i}`));
    expect(h.stack).toHaveLength(MAX_ENTRIES);
    expect(h.idx).toBe(60);
    expect(h.breadcrumb().map((e) => e.label)).toEqual(["T54 VAL", "T55 VAL", "T56 VAL", "T57 VAL", "T58 VAL", "T59 VAL"]);
  });
});

describe("recall", () => {
  it("keeps 50, no consecutive duplicates, Up/Down positions", () => {
    let r: string[] = [];
    for (let i = 0; i < 55; i++) r = addRecall(r, `L${i}`);
    r = addRecall(r, "L54");
    expect(r).toHaveLength(50);
    expect(recallAt(r, 0)).toBe("L54");
    expect(recallAt(r, -1)).toBe("");
  });
});

describe("data-cmd equals what typing would run", () => {
  it("tabs and sub-tabs", () => {
    const route = sec("AAPL", "SURF", "3.1");
    const { tabs, subtabs } = securityTabs(route, reg);
    for (const t of [...tabs, ...subtabs]) {
      const cmd = resolve(t.number, { route }, reg);
      expect(cmd?.kind).toBe("nav");
      if (cmd?.kind === "nav") expect(path(cmd.route)).toBe(path(t.route));
    }
    const html = renderToStaticMarkup(<FunctionTabs tabs={subtabs} active="3.1" label="Sub-tabs" onRun={() => undefined} />);
    expect(html).toContain('data-cmd="3.2"');
    expect(html).toContain('href="/AAPL/SURF/3.2"');
    expect(html).toContain('aria-current="page"');
  });
  it("breadcrumb crumbs carry their label, which resolves to the same page", () => {
    const h = new HistoryModel();
    h.init(glob("PORT"));
    h.navigate(glob("FX"));
    const html = renderToStaticMarkup(<StatusBar hints={[]} crumbs={h.breadcrumb()} onCrumb={() => undefined} />);
    expect(html).toContain('data-cmd="PORT"');
    const cmd = resolve("PORT", { route: glob("FX") }, reg);
    expect(cmd?.kind === "nav" && path(cmd.route)).toBe("/PORT");
    expect(html).toContain("Enter runs · Esc clears, Esc again goes back · BACK goes back · a number opens that tab");
  });
});

describe("Shell", () => {
  it("renders the command line without placeholder or autocomplete", () => {
    const html = renderToStaticMarkup(<Shell registry={reg} />);
    expect(html).toContain('aria-label="Terminal command line"');
    expect(html).toContain('autoComplete="off"');
    expect(html).not.toContain("placeholder");
    expect(html).toContain('aria-live="polite"');
  });
});
