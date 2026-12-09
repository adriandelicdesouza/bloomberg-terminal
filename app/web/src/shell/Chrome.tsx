// Connects the chrome (#118) to the shell and the API. Presentation lives in chrome.tsx.
import { useQuery } from "@tanstack/react-query";

import { getVal } from "../api/get";
import type { Val } from "../api/val";
import { registry as defaultRegistry } from "../codes/registry";
import type { RouteCtx } from "../codes/route";
import { useShellApi } from "./context";
import { PortfolioStrip, PortfolioSummary, QuoteData, QuoteStrip, Subtitle, TitleBar, quoteFromApi } from "./ChromeParts";

/** The legacy /api/pf/summary body (snake_case, bare values). Null fields stay empty, never invented. */
interface LegacySummary {
  nav_usd: string | null;
  day_pnl_usd: string | null;
  total_pnl_usd: string | null;
  cash_usd: string | null;
  positions: number | null;
  as_of: string | null;
}

function summaryFromLegacy(v: Val<LegacySummary>): Val<PortfolioSummary> {
  if (v.status !== "ok" && v.status !== "stale") return v as Val<PortfolioSummary>;
  const r = v.value as unknown as Record<string, unknown>;
  // The platform API already sends the header's shape (nav, dayPnl, ...); only the legacy body needs mapping.
  if ("nav" in r) return v as unknown as Val<PortfolioSummary>;
  const legacy = r as unknown as LegacySummary;
  const s: PortfolioSummary = {
    nav: legacy.nav_usd ?? "",
    dayPnl: legacy.day_pnl_usd ?? "",
    dayPct: "",
    totalPnl: legacy.total_pnl_usd ?? "",
    cash: legacy.cash_usd ?? "",
    positions: String(legacy.positions ?? 0),
    asOf: legacy.as_of ?? "",
    rates: [],
  };
  return { ...v, value: s } as Val<PortfolioSummary>;
}

/** The header passed to <Shell>: title bar, subtitle and the strip for the route. */
export function Chrome({ route }: { route: RouteCtx }) {
  const api = useShellApi();
  const entry = defaultRegistry.lookup(route.kind === "global" ? route.code : route.func);
  const isSecurity = route.kind === "security";
  const secQuery = useQuery({
    queryKey: ["quote", route.kind === "security" ? route.sec : ""],
    enabled: isSecurity,
    queryFn: () => getVal<QuoteData>(`/api/instruments/${encodeURIComponent(route.kind === "security" ? route.sec : "")}/quote`),
  });
  const portQuery = useQuery({
    queryKey: ["portfolio-summary"],
    enabled: !isSecurity,
    queryFn: async () => summaryFromLegacy(await getVal<LegacySummary>("/api/pf/summary")),
  });
  const context = entry?.context?.(route) ?? "";
  const [ticker = "", exchange = ""] = isSecurity ? route.sec.split(" ") : [];
  const subtitle = entry?.subtitle?.(route) ?? "";
  return (
    <>
      <TitleBar
        context={context}
        fn={entry?.title ?? ""}
        onBack={() => api.run("94")}
        onExport={() => api.run("95")}
        onSettings={() => api.run("96")}
        exportAvailable={entry?.exportable === true}
      />
      <Subtitle text={subtitle} />
      {isSecurity ? (
        <QuoteStrip
          ticker={ticker}
          exchange={exchange}
          currency=""
          quote={quoteFromApi(secQuery.data)}
        />
      ) : (
        <PortfolioStrip summary={portQuery.data as Val<PortfolioSummary> | undefined} />
      )}
    </>
  );
}
