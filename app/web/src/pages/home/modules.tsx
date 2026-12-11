// HOME modules: each is a self-contained card that reads one endpoint and shows only what that
// endpoint returned. A module with no data says why (loading, unavailable, or empty). The browser
// formats values; it computes none. Add a module by adding an entry to HOME_MODULES.
import type { ReactNode } from "react";

import { money } from "../../format";

export interface HomeModule {
  key: string;
  title: string;
  /** The endpoint the module reads. */
  url: string;
  /** How long the answer is fresh, in ms. */
  staleTime: number;
  /** Refresh interval in ms, or false for none. */
  refetchInterval: number | false;
  /** Renders the endpoint's body. Called only when the request answered with data. */
  render: (body: unknown) => ReactNode;
}

const MINUTE = 60_000;

interface Summary {
  nav: string;
  dayPnl: string;
  dayPct: string;
  totalPnl: string;
  cash: string;
  positions: string;
  asOf: string;
}

function Line({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div style={{ display: "flex", justifyContent: "space-between", gap: "12px", padding: "1px 8px" }}>
      <span style={{ color: "var(--text-label)" }}>{label}</span>
      <span className="num">{value}</span>
    </div>
  );
}

function Empty({ text }: { text: string }) {
  return <p style={{ margin: "4px 8px", color: "var(--text-muted)" }}>{text}</p>;
}

/** The portfolio summary, as the portfolio endpoint returns it. */
export const HOME_MODULES: HomeModule[] = [
  {
    key: "portfolio",
    title: "Portfolio",
    url: "/api/pf/summary",
    staleTime: MINUTE,
    refetchInterval: 5 * MINUTE,
    render: (body) => {
      const s = (body as { value?: Summary | null }).value;
      if (!s) return <Empty text="No portfolio summary yet." />;
      return (
        <div>
          <Line label="NAV" value={money(s.nav)} />
          <Line label="Day P&L" value={money(s.dayPnl)} />
          <Line label="Total P&L" value={money(s.totalPnl)} />
          <Line label="Cash" value={money(s.cash)} />
          <Line label="Positions" value={s.positions} />
          <Line label="As of" value={s.asOf} />
        </div>
      );
    },
  },
  {
    key: "watchlist",
    title: "Watchlist",
    url: "/api/wl",
    staleTime: MINUTE,
    refetchInterval: false,
    render: (body) => {
      const items = (body as { items?: unknown[] }).items ?? [];
      if (items.length === 0) return <Empty text="The watchlist is empty. Add a security with WL." />;
      return (
        <div>
          {items.map((item, i) => {
            const row = item as { ticker?: string; symbol?: string; security?: string };
            return <Line key={i} label={row.ticker ?? row.symbol ?? row.security ?? `Item ${i + 1}`} value="" />;
          })}
        </div>
      );
    },
  },
  {
    key: "movers",
    title: "Market movers",
    url: "/api/market/overview",
    staleTime: 5 * MINUTE,
    refetchInterval: false,
    render: (body) => {
      const movers =
        (body as { value?: { movers?: { symbol: string; chg_pct: { value?: string } }[] } | null }).value?.movers ?? [];
      if (movers.length === 0) return <Empty text="No movers stored yet." />;
      return (
        <div>
          {movers.slice(0, 8).map((m) => (
            <Line key={m.symbol} label={m.symbol} value={m.chg_pct.value ? `${m.chg_pct.value}%` : "n/a"} />
          ))}
        </div>
      );
    },
  },
  {
    key: "news",
    title: "News",
    url: "/api/news?limit=6",
    staleTime: 5 * MINUTE,
    refetchInterval: false,
    render: (body) => {
      const rows = (body as { rows?: { title: string; link: string; source_name: string }[] }).rows ?? [];
      if (rows.length === 0) return <Empty text="No headlines right now." />;
      return (
        <ul style={{ margin: 0, padding: "2px 8px 2px 24px" }}>
          {rows.map((r) => (
            <li key={r.link}>
              <a href={r.link} target="_blank" rel="noreferrer">
                {r.title}
              </a>{" "}
              <span style={{ color: "var(--text-muted)" }}>{r.source_name}</span>
            </li>
          ))}
        </ul>
      );
    },
  },
  {
    key: "alerts",
    title: "Alerts",
    url: "/api/alerts/events",
    staleTime: MINUTE,
    refetchInterval: 5 * MINUTE,
    render: (body) => {
      const rows = (body as { rows?: unknown[] }).rows ?? [];
      if (rows.length === 0) return <Empty text="No alert events." />;
      return <Line label="Events" value={rows.length} />;
    },
  },
  {
    key: "jobs",
    title: "Jobs",
    url: "/api/jobs",
    staleTime: MINUTE,
    refetchInterval: 5 * MINUTE,
    render: (body) => {
      const rows = (body as { rows?: { name: string; last_result: string | null }[] }).rows ?? [];
      const failing = rows.filter((r) => r.last_result !== null && r.last_result.startsWith("FAILED"));
      if (rows.length === 0) return <Empty text="No jobs defined." />;
      return (
        <div>
          <Line label="Jobs" value={rows.length} />
          <Line label="Last run failed" value={failing.length} />
          {failing.map((r) => (
            <Line key={r.name} label={r.name} value={r.last_result ?? ""} />
          ))}
        </div>
      );
    },
  },
];

