// Static render tests for AI Drafts. Every state renders against SAMPLE DATA from fixtures/ai.ts.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { appliedDraft, draftRows, narrativeDraft, orderDraft } from "../../fixtures/ai";
import { BANNER, DraftActions, DraftBody, DraftsList, narrativeSegments, shortStamp, subtitle, UNMATCHED_TIP } from "./AiPage";

const html = (el: React.ReactElement) => renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}>{el}</QueryClientProvider>);
const noop = () => undefined;

const list = (over: Partial<Parameters<typeof DraftsList>[0]> = {}) =>
  html(<DraftsList rows={draftRows} state={{ kind: "default" }} selectedId={null} onOpen={noop} runnerEnabled={false} {...over} />);

describe("AI drafts list", () => {
  it("numbers rows from 11, shows the short stamp, kind words and check", () => {
    const out = list();
    expect(out).toContain("11)");
    expect(out).toContain("14)");
    expect(out).toContain("12/06 07:01");
    expect(out).toContain("order levels");
    expect(out).toContain("unmatched figures");
    expect(out).toContain("claude-haiku-5-5");
  });
  it("empty: No drafts, with (runner disabled) while the runner is off", () => {
    expect(list({ rows: [] })).toContain("No drafts (runner disabled)");
    expect(list({ rows: [], runnerEnabled: true })).not.toContain("runner disabled");
  });
  it("loading and unavailable show their state, not rows", () => {
    expect(list({ state: { kind: "unavailable", reason: "HTTP 503" } })).toContain("HTTP 503");
    expect(list({ state: { kind: "loading" } })).not.toContain("11)");
  });
});

describe("AI chrome", () => {
  it("subtitle names the runner state; the banner names the flag", () => {
    expect(subtitle(false)).toBe("DRAFTS ONLY · NOTHING CHANGES WITHOUT YOUR APPROVAL · RUNNER OFF");
    expect(subtitle(true)).toContain("RUNNER ON");
    expect(BANNER).toBe("AI runner disabled (AI_RUNNER_ENABLED=0)");
  });
  it("formats the stamp from the text", () => {
    expect(shortStamp("2026-12-06T07:01:00+00:00")).toBe("12/06 07:01");
    expect(shortStamp("n/a")).toBe("n/a");
  });
});

describe("AI draft detail", () => {
  it("proposal: a Field | Current | Proposed diff and the rationale and tool calls", () => {
    const out = html(<DraftBody draft={orderDraft} showTools />);
    expect(out).toContain("Current");
    expect(out).toContain("400.00");
    expect(out).toContain("410.00");
    expect(out).toContain("Rationale:");
    expect(out).toContain("pf_positions");
  });
  it("tool calls can be hidden", () => {
    expect(html(<DraftBody draft={orderDraft} showTools={false} />)).not.toContain("pf_positions");
  });
  it("an unapproved narrative is labelled Draft and underlines unmatched figures", () => {
    const out = html(<DraftBody draft={narrativeDraft} showTools />);
    expect(out).toContain("Draft");
    expect(out).toContain(`<u title="${UNMATCHED_TIP}"`);
    expect(out).toContain("31.7%");
    expect(out).toContain("Unmatched figures: 31.7%");
  });
  it("an approved narrative loses the Draft label", () => {
    const out = html(<DraftBody draft={{ ...narrativeDraft, status: "applied", unmatched: [] }} showTools />);
    expect(out).not.toContain('role="note"');
  });
  it("splits a narrative around unmatched figures", () => {
    expect(narrativeSegments("a 1.5% b", ["1.5%"])).toEqual([
      { text: "a ", bad: false },
      { text: "1.5%", bad: true },
      { text: " b", bad: false },
    ]);
  });
});

describe("AI actions", () => {
  const actions = (draft = orderDraft, pending: "approve" | "reject" | null = null) =>
    html(<DraftActions draft={draft} pending={pending} busy={false} onAsk={noop} onConfirm={noop} onCancel={noop} onEdit={noop} />);
  it("shows A, R and E as buttons", () => {
    const out = actions();
    expect(out).toContain("A approve");
    expect(out).toContain("R reject");
    expect(out).toContain("E edit");
    expect(out).not.toContain("disabled");
  });
  it("an applied draft disables approve with the Applied tooltip", () => {
    const out = actions(appliedDraft);
    expect(out).toContain("disabled");
    expect(out).toContain('title="Applied 12/06 08:15"');
  });
  it("asks for Y before approve or reject runs", () => {
    expect(actions(orderDraft, "approve")).toContain("Confirm approve?");
  });
});
