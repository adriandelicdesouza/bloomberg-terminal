// SAMPLE DATA for the AI Drafts page tests. Not real drafts and never shown by the live page.
import type { DraftDetail, DraftRow } from "../pages/ai/AiPage";

export const SAMPLE_LABEL = "SAMPLE DATA";

export const draftRows: DraftRow[] = [
  { id: 42, created_at: "2026-12-06T07:01:00+00:00", kind: "order_level_change", subject: "MSFT", status: "draft", post_check: "ok", model: "claude-haiku-5-5" },
  { id: 41, created_at: "2026-12-05T21:30:00+00:00", kind: "narrative", subject: "AAPL", status: "draft", post_check: "unmatched figures", model: "claude-haiku-5-5" },
  { id: 40, created_at: "2026-12-05T07:00:00+00:00", kind: "watchlist_change", subject: "NVDA", status: "applied", post_check: "ok", model: "claude-haiku-5-5" },
  { id: 39, created_at: "2026-12-04T07:00:00+00:00", kind: "trade_proposal", subject: "Portfolio", status: "rejected", post_check: "ok", model: "claude-haiku-5-5" },
];

export const orderDraft: DraftDetail = {
  id: 42,
  kind: "order_level_change",
  subject: "MSFT",
  diff: [{ field: "SL", current: "400.00", proposed: "410.00" }],
  rationale: `${SAMPLE_LABEL}: raise the stop under the last swing low`,
  tool_refs: [{ tool: "pf_positions", args: { ticker: "MSFT" }, at: "2026-12-06T07:00:30+00:00" }],
  post_check: "ok",
  unmatched: [],
  model: "claude-haiku-5-5",
  created_at: "2026-12-06T07:01:00+00:00",
  status: "draft",
};

export const narrativeDraft: DraftDetail = {
  id: 41,
  kind: "narrative",
  subject: "AAPL",
  body: "Fair value is $412.50 and the margin is 31.7% this year.",
  tool_refs: [],
  post_check: "unmatched figures",
  unmatched: ["31.7%"],
  model: "claude-haiku-5-5",
  created_at: "2026-12-05T21:30:00+00:00",
  status: "draft",
};

export const appliedDraft: DraftDetail = { ...orderDraft, id: 40, status: "applied", decided_at: "2026-12-06T08:15:00+00:00" };
