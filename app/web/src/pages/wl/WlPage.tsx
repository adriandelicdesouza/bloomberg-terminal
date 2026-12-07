// WL: Watchlist (docs/spec/frontend/pages/WL.md). Add and remove are optimistic with rollback on error.
// Routes: GET /api/wl (untyped dict in schema.gen.ts), POST /api/wl {instrument_id, tags}, DELETE /api/wl/{instrument_id}.
// Adding resolves the typed ticker with GET /api/instruments/resolve first. The route returns no market data.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { apiFetch, getJson, ApiError } from "../../api/client";
import type { ResolveResponse } from "../../api/schema.gen";
import type { Val } from "../../api/val";
import { DataTable, FormField, Panel, type Column, type PanelState } from "../../design";
import type { PageProps } from "../../codes/registry";
import { count, pct, pctChg, price } from "../../format";
import { cssVar } from "../../theme/tokens";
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
  items: { instrument_id: number; note: string | null; tags: string[]; added_at: string }[];
}

function toWatchRow(item: WatchBody["items"][number]): WatchRow {
  const none = (reason: string): Val<string> => ({ status: "unavailable", reason });
  const id = String(item.instrument_id);
  return {
    id,
    instrument_id: id,
    ticker: `#${id}`,
    display_name: `Instrument ${id}`,
    tags: item.tags,
    last: none("not in /api/wl"),
    day_pct: none("not in /api/wl"),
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
  { key: "name", label: "Security", field: (r) => asVal(r.display_name), format: (s) => s, align: "left", sortable: true, sortAs: "text", command: (r) => r.ticker },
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

export function WatchlistPanel({ state, rows }: { state: PanelState; rows?: WatchRow[] }) {
  const [sort, setSort] = useState<{ key: string; dir: "asc" | "desc" }>({ key: "name", dir: "asc" });
  return (
    <Panel title="Watchlist ▾" state={state}>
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

/** Keys the same as the command line: WL ADD <TICKER> [TAG...] and WL DEL <TICKER>. */
export function parseArg(arg: string | undefined): { op: "ADD" | "DEL"; ticker: string; tags: string[] } | null {
  const t = (arg ?? "").trim().split(/\s+/).filter(Boolean);
  if (t.length < 2) return null;
  const op = t[0];
  if (op !== "ADD" && op !== "DEL") return null;
  return { op, ticker: t[1] as string, tags: t.slice(2) };
}

export function WlPage({ route }: PageProps) {
  const queryClient = useQueryClient();
  const [ticker, setTicker] = useState("");
  const [tags, setTags] = useState("");
  const [message, setMessage] = useState("");
  const wl = useQuery({
    queryKey: ["wl"],
    queryFn: async (): Promise<WatchResponse> => {
      const body = await getJson<WatchBody>("/api/wl");
      return { rows: body.items.map(toWatchRow), as_of: "" };
    },
    staleTime: REFRESH_MS,
  });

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

  // The command line form: WL ADD <TICKER> [TAG...] runs at once; WL DEL needs the Remove button (not the typed Y yet).
  const typed = parseArg(route.kind === "global" ? route.arg : undefined);
  const typedKey = typed ? `${typed.op} ${typed.ticker} ${typed.tags.join(" ")}` : "";
  useEffect(() => {
    if (typed?.op === "ADD") add.mutate({ ticker: typed.ticker, tags: typed.tags });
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

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "8px", padding: "8px" }}>
      {typed?.op === "DEL" && <p role="status" style={{ margin: "0 8px", color: cssVar("text.muted") }}>Remove {typed.ticker}: press its Remove button below</p>}
      <AddPanel ticker={ticker} tags={tags} onTicker={setTicker} onTags={setTags} onAdd={onAdd} busy={add.isPending} message={message} />
      <WatchlistPanel state={queryState(wl)} rows={wl.data?.rows} />
      {wl.data && wl.data.rows.length > 0 && (
        <nav aria-label="Remove a watchlist name" style={{ padding: "0 8px", display: "flex", gap: "8px", flexWrap: "wrap" }}>
          {wl.data.rows.map((r) => (
            <button key={r.id} type="button" disabled={remove.isPending || r.instrument_id === ""} onClick={() => remove.mutate(r)} style={{ font: "inherit", fontSize: "12px" }}>
              Remove {r.ticker}
            </button>
          ))}
        </nav>
      )}
    </div>
  );
}

export default WlPage;
