// PORT: Portfolio Overview (docs/spec/frontend/pages/PORT.md). Tab 1 Holdings; tabs 2-4 (#226) are in PortExtras.tsx.
// Tabs are the `tab` query value: PORT 2 opens Stats (the shell writes it; see codes/resolve.ts).
import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";

import { registry } from "../../codes/registry";
import { resolve } from "../../codes/resolve";
import type { Command } from "../../codes/route";
import { getJson } from "../../api/client";
import { cssVar } from "../../theme/tokens";
import { useQueryParam, useRowNumbers } from "../../shell/context";
import { queryState } from "../shared/data";
import { ALLOC_BY, AllocationPanel, type AllocBy, HOLDINGS_FIRST, HoldingsPanel, type HoldingsResponse, type AllocationResponse, WARN_FIRST, WarningsPanel, type WarningsResponse } from "./PortViews";
import { ChecksTab, HistoryTab, StatsTab } from "./PortExtras";

const REFRESH_MS = 60_000;
/** Holdings rows 11-39 are numbered; 40 and above are not typeable. */
const HOLDINGS_ROWS = 29;

/** The Holdings tab: holdings, allocation and warnings, with the row numbers 11-39 and 51-59. */
export function HoldingsTab() {
  const [byRaw, setBy] = useQueryParam("by", "class");
  const by: AllocBy = (ALLOC_BY as readonly string[]).includes(byRaw) ? (byRaw as AllocBy) : "class";
  const holdings = useQuery({ queryKey: ["pf", "holdings"], queryFn: () => getJson<HoldingsResponse>("/api/pf/holdings"), refetchInterval: REFRESH_MS });
  const alloc = useQuery({ queryKey: ["pf", "allocation", by], queryFn: () => getJson<AllocationResponse>(`/api/pf/allocation?by=${by}`), refetchInterval: REFRESH_MS });
  const warnings = useQuery({ queryKey: ["pf", "warnings"], queryFn: () => getJson<WarningsResponse>("/api/pf/warnings"), refetchInterval: REFRESH_MS });

  // NN typed on this page runs the row's own command (its API link), resolved with the same grammar.
  const rowMap = useMemo(() => {
    const m: Record<number, Command> = {};
    (holdings.data?.rows ?? []).slice(0, HOLDINGS_ROWS).forEach((r, i) => {
      const c = resolve(r.link, { route: null }, registry);
      if (c) m[HOLDINGS_FIRST + i] = c;
    });
    (warnings.data?.rows ?? []).slice(0, 9).forEach((w, i) => {
      const c = w.link ? resolve(w.link, { route: null }, registry) : null;
      if (c) m[WARN_FIRST + i] = c;
    });
    return m;
  }, [holdings.data, warnings.data]);
  useRowNumbers(rowMap);

  return (
    <>
      <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", padding: "8px" }}>
        <div style={{ flex: "999 1 700px", display: "flex", flexDirection: "column", gap: "8px" }}>
          <HoldingsPanel state={queryState(holdings)} data={holdings.data} />
        </div>
        <div style={{ flex: "1 1 300px", display: "flex", flexDirection: "column", gap: "8px" }}>
          <nav aria-label="Allocation by" style={{ display: "flex", gap: "8px", fontSize: "12px" }}>
            {ALLOC_BY.map((b) => (
              <button
                key={b}
                type="button"
                aria-pressed={b === by}
                onClick={() => setBy(b)}
                style={{ background: "none", border: 0, font: "inherit", padding: 0, cursor: "pointer", color: cssVar(b === by ? "text.value" : "text.secondary") }}
              >
                By {b}
              </button>
            ))}
          </nav>
          <AllocationPanel state={queryState(alloc)} data={alloc.data} by={by} />
          <WarningsPanel state={queryState(warnings)} data={warnings.data} />
        </div>
      </div>
    </>
  );
}

export function PortPage() {
  const [tab] = useQueryParam("tab", "1");
  if (tab === "2") return <StatsTab />;
  if (tab === "3") return <HistoryTab />;
  if (tab === "4") return <ChecksTab />;
  return <HoldingsTab />;
}

export default PortPage;
