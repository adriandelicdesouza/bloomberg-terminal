// Filing statements for one equity, charted in statement order (docs/spec/frontend/pages/SEC-DCF.md).
// One stacked chart per line item, in USD millions. The API gives the values; the browser only draws them.
import { useQuery } from "@tanstack/react-query";

import { getJson } from "../../../api/client";
import type { Val } from "../../../api/val";
import { LineChart } from "../../../charts";
import { Panel, type PanelState } from "../../../design";
import { money } from "../../../format";
import { cssVar } from "../../../theme/tokens";

interface StatementPoint {
  year: string;
  value: string | null;
}

interface StatementLine {
  key: string;
  label: string;
  points: StatementPoint[];
}

interface StatementsBody {
  statements: { name: string; items: StatementLine[] }[];
  unit: string;
}

const COLOURS = ["chart.s1", "chart.s2", "chart.s3", "chart.s4"] as const;

export function StatementsPanel({ instrumentId }: { instrumentId: number }) {
  const q = useQuery({
    queryKey: ["val", "statements", instrumentId],
    queryFn: () => getJson<Val<StatementsBody>>(`/api/val/${instrumentId}/statements/history`),
  });
  const body = q.data && (q.data.status === "ok" || q.data.status === "stale") ? q.data.value : undefined;
  const reason = q.data && body === undefined ? ((q.data as { reason?: string }).reason ?? "not available") : undefined;
  const state: PanelState = q.isError
    ? { kind: "error", status: "network", retryInS: 60 }
    : q.data
      ? body
        ? { kind: "default" }
        : { kind: "unavailable", reason: reason ?? "not available", source: "SEC companyfacts" }
      : { kind: "loading" };
  return (
    <Panel title="Filing statements (USD m) ▾" state={state}>
      {body &&
        body.statements.map((st) => (
          <section key={st.name} aria-label={st.name} style={{ display: "grid", gap: "6px", padding: "4px 8px" }}>
            <p style={{ margin: 0, color: cssVar("text.label"), fontWeight: 500 }}>{st.name}</p>
            {st.items.map((item, i) => (
              <StatementChart key={item.key} item={item} colour={COLOURS[i % COLOURS.length] ?? "chart.s1"} />
            ))}
          </section>
        ))}
    </Panel>
  );
}

function StatementChart({ item, colour }: { item: StatementLine; colour: (typeof COLOURS)[number] }) {
  const points = item.points.filter((p): p is { year: string; value: string } => p.value !== null).map((p) => [p.year, p.value] as [string, string]);
  if (points.length === 0) {
    return <p style={{ margin: 0, color: cssVar("text.muted") }}>{item.label}: not reported</p>;
  }
  return (
    <div>
      <p style={{ margin: "0 0 1px", color: cssVar("text.muted"), fontSize: "12px" }}>{item.label}</p>
      <LineChart ariaLabel={`${item.label} history, USD m`} series={[{ name: item.label, points, colourToken: colour }]} xType="time" yFormat={(s) => money(s)} height={90} />
    </div>
  );
}
