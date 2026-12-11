// WL: Watchlist (docs/spec/frontend/pages/WL.md). Add and remove are optimistic with rollback on error.
// Routes: GET /api/wl (untyped dict in schema.gen.ts), POST /api/wl {instrument_id, tags}, DELETE /api/wl/{instrument_id}.
// Adding resolves the typed ticker with GET /api/instruments/resolve first. The route returns no market data.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { apiFetch, getJson, ApiError } from "../../api/client";
import type { ResolveResponse } from "../../api/schema.gen";
import type { Val } from "../../api/val";
import { DataTable, FormField, Panel, type Column, type MenuItem, type PanelState } from "../../design";
import type { PageProps } from "../../codes/registry";
import { count, pct, pctChg, price } from "../../format";
import { cssVar } from "../../theme/tokens";
import { useQueryParam } from "../../shell/context";
import { asVal, missingVal, queryState } from "../shared/data";

export interface WatchRow {
  id: string;
  instrument_id: string;
  ticker: string;
  display_name: string;
  tags: string[];
  last: Val<string>;
  day_pct: Val<string>;
  spark_1m: Val<string>;
  fv_gap_pct: Val<string>;
  iv30: Val<string>;
  iv_rank: Val<string>;
  verdict: Val<string>;
  added_at: string;
}

export interface WatchResponse {
  rows: WatchRow[];
  as_of: string;
}

/**
 * PROPOSED: GET /api/wl is untyped in schema.gen.ts. The item fields are what the route returns today
 * (app/api/routers/wl.py). The route has no ticker or market data, so the page shows those as unavailable.
 */
export interface WatchBody {
  status?: string;
  items: {
    instrument_id: number;
    display_symbol: string | null;
    name: string | null;
    note: string | null;
    tags: string[];
    added_at: string;
    last: string | null;
    day_pct: string | null;
    as_of: string | null;
    source: string | null;
    closes: string[];
  }[];
}

export function toWatchRow(item: WatchBody["items"][number]): WatchRow {
  const none = (reason: string): Val<string> => ({ status: "unavailable", reason });
  const id = String(item.instrument_id);
  return {
    id,
    instrument_id: id,
    // Securities are shown by name with the ticker beside it. The instrument id is never shown.
    ticker: item.display_symbol ?? "",
    display_name: item.name || "Name not stored",
    tags: item.tags,
    last: item.last !== null ? { status: "ok", value: item.last, source: item.source ?? "", as_of: item.as_of ?? "" } : none("no daily close stored"),
    day_pct: item.day_pct !== null ? { status: "ok", value: item.day_pct, source: item.source ?? "", as_of: item.as_of ?? "" } : none(item.last !== null ? "only one stored close" : "no daily close stored"),
    spark_1m: none("not in /api/wl"),
    fv_gap_pct: none("not in /api/wl"),
    iv30: none("not in /api/wl"),
    iv_rank: none("not in /api/wl"),
    verdict: none("not in /api/wl"),
    added_at: item.added_at,
  };
}

const WL_FIRST = 11;
const REFRESH_MS = 60_000;

export const watchColumns: Column<WatchRow>[] = [
  { key: "name", label: "Security", field: (r) => asVal(r.ticker ? `${r.display_name} ${r.ticker}` : r.display_name), format: (s) => s, align: "left", sortable: true, sortAs: "text", command: (r) => r.ticker },
  { key: "tags", label: "Tags", field: (r) => asVal(r.tags.join(", ")), format: (s) => s, align: "left", sortable: true, sortAs: "text" },
  { key: "last", label: "Last", field: (r) => r.last, format: price },
  { key: "day", label: "Day", field: (r) => r.day_pct, format: pctChg, colour: "sign", sortable: true },
  { key: "spark", label: "1M", field: () => missingVal("sparkline not built yet"), format: (s) => s },
  { key: "fv", label: "FV Gap", field: (r) => r.fv_gap_pct, format: pctChg, sortable: true, command: (r) => `${r.ticker} VAL` },
  { key: "iv30", label: "IV30", field: (r) => r.iv30, format: (s) => pct(s, "iv"), sortable: true, command: (r) => `${r.ticker} SURF` },
  { key: "ivr", label: "IVR", field: (r) => r.iv_rank, format: count, sortable: true },
  {
    key: "signal",
    label: "Signal",
    field: (r) => r.verdict,
    format: (s) => s,
    sortable: true,
    sortAs: "text",
    colour: "flag",
    flagColours: { LONG: "text.up", SHORT: "text.down", NEUTRAL: "text.value" },
  },
  { key: "added", label: "Added", field: (r) => asVal(r.added_at), format: (s) => s, sortable: true, sortAs: "text" },
];

export type WlSort = { key: string; dir: "asc" | "desc" };

export function WatchlistPanel({ state, rows, menu = [], sort: sortProp, onSort: onSortProp }: { state: PanelState; rows?: WatchRow[]; menu?: MenuItem[]; sort?: WlSort; onSort?: (s: WlSort) => void }) {
  const [localSort, setLocalSort] = useState<WlSort>({ key: "name", dir: "asc" });
  const sort = sortProp ?? localSort;
  const setSort = onSortProp ?? setLocalSort;
  return (
    <Panel title="Watchlist ▾" state={state} menu={menu}>
      {rows && (
        <DataTable
          caption="Watchlist"
          columns={watchColumns}
          rows={rows}
          rowNumberStart={WL_FIRST}
          sort={sort}
          onSort={setSort}
          emptyMessage="Watchlist is empty · type WL ADD <TICKER>"
        />
      )}
    </Panel>
  );
}

export function AddPanel(p: { ticker: string; tags: string; onTicker: (v: string) => void; onTags: (v: string) => void; onAdd: () => void; busy: boolean; message: string }) {
  return (
    <Panel title="Add ▾">
      <form
        style={{ display: "flex", gap: "8px", alignItems: "flex-end", padding: "4px 8px", flexWrap: "wrap" }}
        onSubmit={(e) => {
          e.preventDefault();
          p.onAdd();
        }}
      >
        <FormField n={1} label="Security" name="ticker" type="text" value={p.ticker} onChange={p.onTicker} />
        <FormField n={2} label="Tags" name="tags" type="text" value={p.tags} onChange={p.onTags} />
        <button type="submit" disabled={p.busy} aria-disabled={p.busy || undefined}>
          {p.busy ? "Adding…" : "3) Add"}
        </button>
        <span role="status" style={{ color: cssVar(p.message.startsWith("Added") ? "text.value" : "text.message") }}>
          {p.message}
        </span>
      </form>
    </Panel>
  );
}

/** Keys the same as the command line: WL ADD <TICKER> [TAG...], WL DEL <TICKER> and WL TAG <TICKER> <TAG>. */
export function parseArg(arg: string | undefined): { op: "ADD" | "DEL" | "TAG"; ticker: string; tags: string[] } | null {
  const t = (arg ?? "").trim().split(/\s+/).filter(Boolean);
  if (t.length < 2) return null;
  const op = t[0];
  if (op !== "ADD" && op !== "DEL" && op !== "TAG") return null;
  if (op === "TAG" && t.length !== 3) return null;
  return { op, ticker: t[1] as string, tags: t.slice(2) };
}

/** Typed-Y confirmation for WL DEL: the Remove happens only when the typed text is exactly Y. */
export function DeleteConfirm({ ticker, text, busy, onText, onConfirm, onCancel }: { ticker: string; text: string; busy: boolean; onText: (v: string) => void; onConfirm: () => void; onCancel: () => void }) {
  return (
    <form
      aria-label={`Remove ${ticker}`}
      style={{ display: "flex", gap: "8px", alignItems: "center", padding: "0 8px", flexWrap: "wrap" }}
      onSubmit={(e) => {
        e.preventDefault();
        if (text === "Y") onConfirm();
      }}
    >
      <label>
        Type Y to remove {ticker}{" "}
        <input aria-label={`Type Y to remove ${ticker}`} value={text} onChange={(e) => onText(e.target.value)} style={{ background: cssVar("bg.input"), color: cssVar("text.value"), border: 0, font: "inherit", width: "3ch" }} />
      </label>
      <button type="submit" disabled={busy || text !== "Y"} aria-disabled={busy || text !== "Y" || undefined}>
        {busy ? "Removing…" : "Remove"}
      </button>
      <button type="button" onClick={onCancel}>
        Cancel
      </button>
    </form>
  );
}

export function WlPage({ route }: PageProps) {
  const queryClient = useQueryClient();
  const [ticker, setTicker] = useState("");
  const [tags, setTags] = useState("");
  const [message, setMessage] = useState("");
  const [sort, setSort] = useState<WlSort>({ key: "name", dir: "asc" });
  const [tagFilter, setTagFilter] = useQueryParam("tag", "");
  const [filterOpen, setFilterOpen] = useState(false);
  const [filterDraft, setFilterDraft] = useState("");
  const [pendingDel, setPendingDel] = useState<WatchRow | null>(null);
  const [delText, setDelText] = useState("");
  const wl = useQuery({
    queryKey: ["wl"],
    queryFn: async (): Promise<WatchResponse> => {
      const body = await getJson<WatchBody>("/api/wl");
      return { rows: body.items.map(toWatchRow), as_of: "" };
    },
    staleTime: REFRESH_MS,
  });

  /** Find a watchlist row by typed ticker: resolve it first, then match the instrument id. */
  const findRow = async (typed: string): Promise<WatchRow | undefined> => {
    const found = await getJson<ResolveResponse>(`/api/instruments/resolve?q=${encodeURIComponent(typed)}`);
    const id = found.matches[0]?.id;
    return (queryClient.getQueryData<WatchResponse>(["wl"])?.rows ?? []).find((r) => r.instrument_id !== "" && String(id) === r.instrument_id);
  };

  const add = useMutation({
    mutationFn: async (v: { ticker: string; tags: string[] }) => {
      const found = await getJson<ResolveResponse>(`/api/instruments/resolve?q=${encodeURIComponent(v.ticker)}`);
      const match = found.matches[0];
      if (!match) throw new ApiError(404, null, `no instrument matches ${v.ticker}`);
      const res = await apiFetch("/api/wl", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ instrument_id: match.id, tags: v.tags }) });
      if (!res.ok) throw new ApiError(res.status, null, `HTTP ${res.status}`);
    },
    onMutate: async (v) => {
      await queryClient.cancelQueries({ queryKey: ["wl"] });
      const previous = queryClient.getQueryData<WatchResponse>(["wl"]);
      const placeholder: WatchRow = {
        id: `pending-${v.ticker}`,
        instrument_id: "",
        ticker: v.ticker,
        display_name: v.ticker,
        tags: v.tags,
        last: missingVal("warming up"),
        day_pct: missingVal("warming up"),
        spark_1m: missingVal("warming up"),
        fv_gap_pct: missingVal("warming up"),
        iv30: missingVal("warming up"),
        iv_rank: { status: "warming_up", reason: "new name: data not yet computed" },
        verdict: missingVal("warming up"),
        added_at: "",
      };
      queryClient.setQueryData<WatchResponse>(["wl"], { rows: [...(previous?.rows ?? []), placeholder], as_of: previous?.as_of ?? "" });
      return { previous };
    },
    onError: (err, v, ctx) => {
      queryClient.setQueryData(["wl"], ctx?.previous);
      setMessage(`Add ${v.ticker} rolled back: ${err instanceof ApiError ? err.message : "API unreachable"}`);
    },
    onSuccess: (_d, v) => setMessage(`Added ${v.ticker}`),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: ["wl"] }),
  });

  const remove = useMutation({
    mutationFn: async (row: WatchRow) => {
      const res = await apiFetch(`/api/wl/${encodeURIComponent(row.instrument_id)}`, { method: "DELETE" });
      if (!res.ok) throw new ApiError(res.status, null, `HTTP ${res.status}`);
    },
    onMutate: async (row) => {
      await queryClient.cancelQueries({ queryKey: ["wl"] });
      const previous = queryClient.getQueryData<WatchResponse>(["wl"]);
      queryClient.setQueryData<WatchResponse>(["wl"], { rows: (previous?.rows ?? []).filter((r) => r.instrument_id !== row.instrument_id), as_of: previous?.as_of ?? "" });
      return { previous };
    },
    onError: (err, row, ctx) => {
      queryClient.setQueryData(["wl"], ctx?.previous);
      setMessage(`Remove ${row.ticker} rolled back: ${err instanceof ApiError ? err.message : "API unreachable"}`);
    },
    onSuccess: (_d, row) => setMessage(`Removed ${row.ticker}`),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: ["wl"] }),
  });

  // WL TAG <TICKER> <TAG>: the route replaces the tag list, so the new list is the old tags plus this one.
  const tag = useMutation({
    mutationFn: async (v: { ticker: string; tag: string }) => {
      const row = await findRow(v.ticker);
      if (!row) throw new ApiError(404, null, `${v.ticker} is not on the watchlist`);
      const next = row.tags.includes(v.tag) ? row.tags : [...row.tags, v.tag];
      const res = await apiFetch(`/api/wl/${encodeURIComponent(row.instrument_id)}/tags`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ tags: next }) });
      if (!res.ok) throw new ApiError(res.status, null, `HTTP ${res.status}`);
    },
    onError: (err, v) => setMessage(`Tag ${v.tag} on ${v.ticker} not saved: ${err instanceof ApiError ? err.message : "API unreachable"}`),
    onSuccess: (_d, v) => setMessage(`Tagged ${v.ticker} ${v.tag}`),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: ["wl"] }),
  });

  // Typed commands: WL ADD / TAG run at once; WL DEL opens the typed-Y confirmation for that name.
  const typed = parseArg(route.kind === "global" ? route.arg : undefined);
  const typedKey = typed ? `${typed.op} ${typed.ticker} ${typed.tags.join(" ")}` : "";
  useEffect(() => {
    if (!typed) return;
    if (typed.op === "ADD") add.mutate({ ticker: typed.ticker, tags: typed.tags });
    else if (typed.op === "TAG") tag.mutate({ ticker: typed.ticker, tag: typed.tags[0] ?? "" });
    else {
      void findRow(typed.ticker).then((row) => {
        if (row) setPendingDel(row);
        else setMessage(`${typed.ticker} is not on the watchlist`);
      });
    }
    // Runs once per typed command; the key identifies it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [typedKey]);

  const onAdd = () => {
    const t = ticker.trim().toUpperCase();
    if (!t) return setMessage("Enter a ticker first");
    setTicker("");
    setTags("");
    add.mutate({ ticker: t, tags: tags.split(/[,\s]+/).filter(Boolean) });
  };

  const rows = (wl.data?.rows ?? []).filter((r) => tagFilter === "" || r.tags.includes(tagFilter));
  const menu: MenuItem[] = [
    { label: "Filter by tag…", onSelect: () => setFilterOpen(true) },
    { label: "Clear tag filter", onSelect: () => setTagFilter("") },
    { label: "Sort by Security", onSelect: () => setSort({ key: "name", dir: "asc" }) },
    { label: "Sort by Day", onSelect: () => setSort({ key: "day", dir: "desc" }) },
    { label: "Sort by Signal", onSelect: () => setSort({ key: "signal", dir: "asc" }) },
    { label: "Sort by Added", onSelect: () => setSort({ key: "added", dir: "desc" }) },
  ];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "8px", padding: "8px" }}>
      <AddPanel ticker={ticker} tags={tags} onTicker={setTicker} onTags={setTags} onAdd={onAdd} busy={add.isPending} message={message} />
      {filterOpen && (
        <form
          aria-label="Filter by tag"
          style={{ display: "flex", gap: "8px", alignItems: "center", padding: "0 8px" }}
          onSubmit={(e) => {
            e.preventDefault();
            setTagFilter(filterDraft.trim());
            setFilterOpen(false);
          }}
        >
          <label>
            Tag{" "}
            <input aria-label="Tag to filter by" value={filterDraft} onChange={(e) => setFilterDraft(e.target.value)} style={{ background: cssVar("bg.input"), color: cssVar("text.value"), border: 0, font: "inherit" }} />
          </label>
          <button type="submit">Filter</button>
        </form>
      )}
      {tagFilter !== "" && <p style={{ margin: "0 8px", color: cssVar("text.label") }}>Filtered by tag {tagFilter}</p>}
      <WatchlistPanel state={queryState(wl)} rows={wl.data ? rows : undefined} menu={menu} sort={sort} onSort={setSort} />
      {pendingDel && (
        <DeleteConfirm
          ticker={pendingDel.ticker}
          text={delText}
          busy={remove.isPending}
          onText={setDelText}
          onCancel={() => {
            setPendingDel(null);
            setDelText("");
          }}
          onConfirm={() => {
            remove.mutate(pendingDel);
            setPendingDel(null);
            setDelText("");
          }}
        />
      )}
    </div>
  );
}

export default WlPage;
