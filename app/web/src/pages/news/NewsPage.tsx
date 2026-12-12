// NEWS (#151, docs/spec/frontend/pages/NEWS.md): stored headlines from GET /api/news.
// Text only: no article bodies. The API keeps every value; this page formats and filters
// the rows it returns (the source and since filters are sent to the API, not applied here).
import { useEffect, useState } from "react";

import type { PageProps } from "../../codes/registry";
import { Banner, DataTable, Panel, useDispatch, type Column, type MenuItem } from "../../design";
import { useRowNumbers } from "../../shell/context";
import { LOCAL_KEY_EVENT } from "../../shell/events";
import type { Command } from "../../codes/route";
import { loadedState, useLoaded } from "../shared/apiData";
import { rowIndex } from "../shared/rownum";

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
  sources_status: Record<string, { ok: boolean; reason: string | null }>;
  as_of: string | null;
}

/** Each feed that failed, as the banner text the spec names: "GDELT unavailable: <reason>". */
export function feedBanners(status: NewsBody["sources_status"] | undefined): string[] {
  return Object.entries(status ?? {})
    .filter(([, v]) => !v.ok)
    .map(([feed, v]) => `${feed} unavailable: ${v.reason ?? "no reason given"}`);
}

export const UNFILTERED_NOTICE = "RSS shows unfiltered general headlines, not matches for this query or ticker.";

/** Notice for a scoped view (query or ticker) whose rows include unfiltered RSS headlines
 * because GDELT is unavailable or the source filter is RSS. Null when it does not apply. */
export function unfilteredNotice(
  scope: { q?: string; instrument?: string },
  source: SourceFilter,
  body: Pick<NewsBody, "rows" | "sources_status"> | undefined,
): string | null {
  if (!scope.q && !scope.instrument) return null;
  if (!body || !body.rows.some((r) => r.feed.toLowerCase() === "rss")) return null;
  const gdeltDown = Object.entries(body.sources_status ?? {}).some(([k, v]) => k.toLowerCase() === "gdelt" && !v.ok);
  return source === "rss" || gdeltDown ? UNFILTERED_NOTICE : null;
}

/** Rows 11-93 are the page: 83 headlines, numbered as the table shows them. */
export const FIRST_ROW = 11;
export const LAST_ROW = 93;
export const MAX_ROWS_SHOWN = LAST_ROW - FIRST_ROW + 1;
/** Refresh per NEWS.md: 5 min stale time and a 5 min refetch. */
export const REFRESH_MS = 5 * 60_000;

export type SourceFilter = "all" | "gdelt" | "rss";
export type SinceFilter = "24h" | "7d" | "30d";

/** The query the route is opened with: `NEWS <query>` or `<TICKER> NEWS`. */
export function scopeOf(route: PageProps["route"]): { q?: string; instrument?: string; label: string } {
  if (route.kind === "security") return { instrument: route.sec, label: route.sec };
  const q = route.arg?.trim();
  return q ? { q, label: q } : { label: "ALL" };
}

export function newsUrl(
  scope: { q?: string; instrument?: string },
  source: SourceFilter,
  since: SinceFilter,
  limit: number = MAX_ROWS_SHOWN,
): string {
  const p = new URLSearchParams();
  if (scope.q) p.set("q", scope.q);
  if (scope.instrument) p.set("instrument", scope.instrument);
  if (source !== "all") p.set("source", source);
  p.set("since", since);
  p.set("limit", String(limit));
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

/** Each ticker is a button that dispatches `<TICKER>`, the same as typing it. */
function TickerList({ tickers }: { tickers: string[] }) {
  const dispatch = useDispatch();
  return (
    <>
      {tickers.map((t, i) => (
        <span key={t}>
          {i > 0 ? ", " : ""}
          <button
            type="button"
            data-cmd={t}
            onClick={() => dispatch(t)}
            style={{ background: "none", border: 0, color: "inherit", font: "inherit", padding: 0, cursor: "pointer" }}
          >
            {t}
          </button>
        </span>
      ))}
    </>
  );
}

const ok = (value: string) => ({ status: "ok" as const, value, source: "", as_of: "" });

export const columns: Column<NewsRow>[] = [
  { key: "time", label: "Time", field: (r) => ok(shortTime(r.published_at)), format: (s) => s, align: "left", link: (r) => r.link, newTab: true },
  {
    key: "headline",
    label: "Headline",
    field: (r) => ok(r.title),
    format: (s) => clip(s),
    align: "left",
    link: (r) => r.link,
    newTab: true,
    tooltip: (r) => r.title,
  },
  { key: "source", label: "Source", field: (r) => ok(r.source_name), format: (s) => s, align: "right" },
  { key: "feed", label: "Feed", field: (r) => ok(r.feed), format: (s) => s, align: "right", muted: true },
  {
    key: "tickers",
    label: "Tickers",
    field: (r) => ok(r.tickers.join(", ")),
    format: (s) => s,
    align: "right",
    render: (r) => <TickerList tickers={r.tickers} />,
  },
];

export default function NewsPage({ route }: PageProps) {
  const scope = scopeOf(route);
  const [source, setSource] = useState<SourceFilter>("all");
  const [since, setSince] = useState<SinceFilter>("7d");
  const news = useLoaded<NewsBody>(
    ["news", scope.q ?? "", scope.instrument ?? "", source, since],
    newsUrl(scope, source, since),
    REFRESH_MS,
    REFRESH_MS,
  );

  const menu: MenuItem[] = [
    { label: `Source: ${source}`, onSelect: () => setSource((s) => (s === "all" ? "gdelt" : s === "gdelt" ? "rss" : "all")) },
    { label: `Since: ${since}`, onSelect: () => setSince((s) => (s === "24h" ? "7d" : s === "7d" ? "30d" : "24h")) },
  ];
  const rows = (news.data?.kind === "ok" ? news.data.data.rows : []).slice(0, MAX_ROWS_SHOWN);
  const banners = news.data?.kind === "ok" ? feedBanners(news.data.data.sources_status) : [];
  const notice = unfilteredNotice(scope, source, news.data?.kind === "ok" ? news.data.data : undefined);
  const state = loadedState(news);

  // Typing NN opens that row's article in a new tab; the S key cycles the source filter.
  const rowMap: Record<number, Command> = {};
  rows.forEach((r, i) => {
    if (r.link) rowMap[FIRST_ROW + i] = { kind: "local", key: `open:${FIRST_ROW + i}` };
  });
  useRowNumbers(rowMap);
  useEffect(() => {
    const h = (e: Event) => {
      const key = String((e as CustomEvent<string>).detail);
      if (key === "S") setSource((s) => (s === "all" ? "gdelt" : s === "gdelt" ? "rss" : "all"));
      if (key.startsWith("open:")) {
        const r = rows[rowIndex(key.slice(5), FIRST_ROW, MAX_ROWS_SHOWN)];
        if (r?.link) window.open(r.link, "_blank", "noopener,noreferrer");
      }
    };
    window.addEventListener(LOCAL_KEY_EVENT, h);
    return () => window.removeEventListener(LOCAL_KEY_EVENT, h);
  }, [rows]);

  return (
    <section aria-label="News">
      {banners.map((b) => (
        <Banner key={b} text={b} kind="problem" />
      ))}
      {notice && <Banner text={notice} kind="info" />}
      <Panel title={`Headlines · ${scope.label} ▾`} menu={menu} state={state}>
        <DataTable
          columns={columns}
          rows={rows}
          caption={`Headlines for ${scope.label}`}
          rowNumberStart={FIRST_ROW}
          emptyMessage={scope.q ? `No headlines for "${scope.q}"` : "No headlines"}
        />
      </Panel>
    </section>
  );
}
