// Connects the chrome (#118) to the shell and the API. Presentation lives in chrome.tsx.
import { useQuery } from "@tanstack/react-query";

import { getVal } from "../api/get";
import type { Val } from "../api/val";
import { registry as defaultRegistry } from "../codes/registry";
import type { RouteCtx } from "../codes/route";
import { useShellApi } from "./context";
import { PortfolioStrip, PortfolioSummary, QuoteData, QuoteStrip, Subtitle, TitleBar } from "./ChromeParts";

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
    queryFn: () => getVal<PortfolioSummary>("/api/pf/summary"),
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
          quote={secQuery.data as Val<QuoteData> | undefined}
        />
      ) : (
        <PortfolioStrip summary={portQuery.data as Val<PortfolioSummary> | undefined} />
      )}
    </>
  );
}
