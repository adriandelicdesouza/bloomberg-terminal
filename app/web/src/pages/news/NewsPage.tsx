// NEWS (#151, docs/spec/frontend/pages/NEWS.md): stored headlines from GET /api/news.
// Text only: no article bodies. The API keeps every value; this page formats and filters
// the rows it returns (the source and since filters are sent to the API, not applied here).
import { useState } from "react";

import type { PageProps } from "../../codes/registry";
import { DataTable, Panel, type Column, type MenuItem } from "../../design";
import { loadedState, useLoaded } from "../shared/apiData";

export interface NewsRow {
  published_at: string | null;
  title: string;
  link: string;
  source_name: string;
  feed: string;
  tickers: string[];
}

export interface NewsBody {
  rows: NewsRow[];
  sources_status: Record<string, { last_retrieved_at: string | null }>;
  as_of: string | null;
}

export type SourceFilter = "all" | "gdelt" | "rss";
export type SinceFilter = "24h" | "7d" | "30d";

/** The query the route is opened with: `NEWS <query>` or `<TICKER> NEWS`. */
export function scopeOf(route: PageProps["route"]): { q?: string; instrument?: string; label: string } {
  if (route.kind === "security") return { instrument: route.sec, label: route.sec };
  const q = route.arg?.trim();
  return q ? { q, label: q } : { label: "ALL" };
}

export function newsUrl(scope: { q?: string; instrument?: string }, source: SourceFilter, since: SinceFilter): string {
  const p = new URLSearchParams();
  if (scope.q) p.set("q", scope.q);
  if (scope.instrument) p.set("instrument", scope.instrument);
  if (source !== "all") p.set("source", source);
  p.set("since", since);
  p.set("limit", "50");
  return `/api/news?${p.toString()}`;
}

/** Time as MM/DD HH:MM in the terminal's zone (formatting only). */
export function shortTime(iso: string | null): string {
  if (!iso) return "n/a";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "n/a";
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Toronto",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).formatToParts(d);
  const get = (t: string) => parts.find((p) => p.type === t)?.value ?? "";
  return `${get("month")}/${get("day")} ${get("hour")}:${get("minute")}`;
}

/** Headline text, cut to 100 characters with the full text kept in the tooltip. */
export function clip(title: string): string {
  return title.length > 100 ? `${title.slice(0, 99)}…` : title;
}

export const columns: Column<NewsRow>[] = [
  { key: "time", label: "Time", field: (r) => ({ status: "ok", value: shortTime(r.published_at), source: "", as_of: "" }), format: (s) => s, align: "left" },
  {
    key: "headline",
    label: "Headline",
    field: (r) => ({ status: "ok", value: r.title, source: "", as_of: "" }),
    format: (s) => clip(s),
    align: "left",
    link: (r) => r.link,
  },
  { key: "source", label: "Source", field: (r) => ({ status: "ok", value: r.source_name, source: "", as_of: "" }), format: (s) => s, align: "right" },
  { key: "feed", label: "Feed", field: (r) => ({ status: "ok", value: r.feed, source: "", as_of: "" }), format: (s) => s, align: "right" },
  { key: "tickers", label: "Tickers", field: (r) => ({ status: "ok", value: r.tickers.join(", "), source: "", as_of: "" }), format: (s) => s, align: "right" },
];

export default function NewsPage({ route }: PageProps) {
  const scope = scopeOf(route);
  const [source, setSource] = useState<SourceFilter>("all");
  const [since, setSince] = useState<SinceFilter>("7d");
  const news = useLoaded<NewsBody>(["news", scope.q ?? "", scope.instrument ?? "", source, since], newsUrl(scope, source, since), 5 * 60_000);

  const menu: MenuItem[] = [
    { label: `Source: ${source}`, onSelect: () => setSource((s) => (s === "all" ? "gdelt" : s === "gdelt" ? "rss" : "all")) },
    { label: `Since: ${since}`, onSelect: () => setSince((s) => (s === "24h" ? "7d" : s === "7d" ? "30d" : "24h")) },
  ];
  const rows = news.data?.kind === "ok" ? news.data.data.rows : [];
  const state = loadedState(news);
  return (
    <section aria-label="News">
      <Panel title={`Headlines · ${scope.label} ▾`} menu={menu} state={state}>
        <DataTable
          columns={columns}
          rows={rows}
          caption={`Headlines for ${scope.label}`}
          rowNumberStart={11}
          emptyMessage={scope.q ? `No headlines for "${scope.q}"` : "No headlines"}
        />
      </Panel>
    </section>
  );
}
