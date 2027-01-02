// HOME modules: each is a self-contained card that reads one endpoint and shows only what that
// endpoint returned. A module with no data says why (loading, unavailable, or empty). The browser
// formats values; it computes none. Add a module by adding an entry to HOME_MODULES.
import type { ReactNode } from "react";

import { money } from "../../format";
import { plotNumber } from "../../charts/geometry";
import { useDispatch } from "../../design";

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

function CalHomeBody({ body }: { body: unknown }) {
  const dispatch = useDispatch();
  const events = (body as { events?: { id: string; event_date: string; days_to_event: number; title: string; confidence?: string }[] } | undefined)?.events ?? [];
  const upcoming = events.filter((e) => e.days_to_event >= 0).slice(0, 5);
  return (
    <div>
      {upcoming.length === 0 ? (
        <Empty text="No upcoming catalysts in the next 7 days." />
      ) : (
        upcoming.map((e) => (
          <Line
            key={e.id}
            label={`${e.event_date}${e.confidence === "estimated" ? " (est)" : ""}`}
            value={e.title}
          />
        ))
      )}
      <div style={{ padding: "2px 8px" }}>
        <button
          type="button"
          data-cmd="CAL 7D"
          onClick={() => dispatch("CAL 7D")}
          style={{ background: "none", border: 0, color: "var(--text-label)", font: "inherit", padding: 0, cursor: "pointer" }}
        >
          Open CAL 7D →
        </button>
      </div>
    </div>
  );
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
            const row = item as { name?: string | null; display_symbol?: string | null };
            return <Line key={i} label={row.name || "Name not stored"} value={row.display_symbol ?? ""} />;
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
          {[...movers].sort((a, b) => (plotNumber(b.chg_pct.value) ?? 0) - (plotNumber(a.chg_pct.value) ?? 0)).slice(0, 8).map((m) => (
            <Line key={m.symbol} label={m.symbol} value={m.chg_pct.value ? `${m.chg_pct.value}%` : "n/a"} />
          ))}
        </div>
      );
    },
  },
  {
    key: "holdings-movers",
    title: "Holdings: top gainers and losers",
    url: "/api/pf/holdings",
    staleTime: MINUTE,
    refetchInterval: 5 * MINUTE,
    render: (body) => {
      type HoldingRow = { display_name?: string; day_pnl_pct?: { status?: string; value?: string; reason?: string } };
      const rows = (body as { rows?: HoldingRow[] } | undefined)?.rows ?? [];
      const priced = rows.flatMap((r) =>
        r.day_pnl_pct?.status === "ok" && r.day_pnl_pct.value != null
          ? [{ name: r.display_name ?? "", pct: r.day_pnl_pct.value, num: plotNumber(r.day_pnl_pct.value) ?? 0 }]
          : [],
      );
      if (priced.length === 0) {
        const why = rows.find((r) => r.day_pnl_pct?.reason)?.day_pnl_pct?.reason ?? "no day change stored";
        return <Empty text={`No day change for holdings: ${why}.`} />;
      }
      const sorted = [...priced].sort((a, b) => b.num - a.num);
      const gainers = sorted.filter((r) => r.num >= 0).slice(0, 3);
      const losers = sorted.filter((r) => r.num < 0).slice(-3).reverse();
      return (
        <div>
          <p style={{ margin: "2px 8px", color: "var(--text-muted)" }}>Gainers</p>
          {gainers.map((r) => (
            <Line key={`g-${r.name}`} label={r.name} value={`${r.pct}%`} />
          ))}
          <p style={{ margin: "2px 8px", color: "var(--text-muted)" }}>Losers</p>
          {losers.map((r) => (
            <Line key={`l-${r.name}`} label={r.name} value={`${r.pct}%`} />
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
              <a href={r.link} target="_blank" rel="noreferrer" style={{ color: "inherit", textDecoration: "none" }}>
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
      // Same population as the JOBS page: every defined job, enabled or not (a disabled job never reads FAILED).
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
  {
    key: "calendar",
    title: "Catalysts (7D)",
    url: "/api/markets/calendar?scope=all&window=7d",
    staleTime: 5 * MINUTE,
    refetchInterval: false,
    render: (body) => <CalHomeBody body={body} />,
  },
];

