// Comparable companies on the VAL page (#719, PR 3 of 3). Reads /api/comps/{id}: the subject's
// trading multiples from annual 10-K inputs. The browser only formats the strings the API sends.
// Peers are not chosen in the UI yet, so the panel shows the subject and says so.
import { Panel, type PanelState } from "../../../design";
import { loadedState, useLoaded } from "../../shared/apiData";

export const MULTIPLES = ["EV/EBITDA", "P/E", "EV/Sales"] as const;

export type MultipleOut = { status: "ok"; value: string } | { status: "unavailable"; reason: string };

export type CompsRowOut = {
  ticker: string;
  source: string;
  as_of: string | null;
  status: "ok" | "unavailable";
  multiples: Record<string, MultipleOut>;
};

export type CompsBody = {
  subject: CompsRowOut;
  peers: Record<string, CompsRowOut>;
  stats: Record<string, Record<string, string | number | null>>;
  peer_count: number;
};

export type CompsLine = {
  label: string;
  ticker: string;
  source: string;
  asOf: string;
} & Record<(typeof MULTIPLES)[number], string>;

/** One printed line per multiple set. A missing value prints its reason, never a zero. */
export function multipleText(m: MultipleOut | undefined): string {
  if (!m) return "Unavailable";
  return m.status === "ok" ? `${m.value}x` : `Unavailable (${m.reason})`;
}

/** The subject row for the panel. Pure, so it can be tested without a page. */
export function compsLines(body: CompsBody): CompsLine[] {
  const s = body.subject;
  return [
    {
      label: "Subject",
      ticker: s.ticker,
      source: s.source,
      asOf: s.as_of ?? "—",
      "EV/EBITDA": multipleText(s.multiples["EV/EBITDA"]),
      "P/E": multipleText(s.multiples["P/E"]),
      "EV/Sales": multipleText(s.multiples["EV/Sales"]),
    },
  ];
}

const STALE = 60 * 1000;

export function CompsPanel({ instrumentId }: { instrumentId: number }) {
  const q = useLoaded<CompsBody>(["comps", instrumentId], `/api/comps/${instrumentId}`, STALE);
  const state: PanelState = loadedState(q);
  return (
    <Panel title="Comparables ▾" state={state}>
      {q.data?.kind === "ok" && (
        <>
          <table>
            <caption>Comparable companies</caption>
            <thead>
              <tr>
                <th scope="col">Company</th>
                <th scope="col">Ticker</th>
                {MULTIPLES.map((m) => (
                  <th key={m} scope="col">
                    {m}
                  </th>
                ))}
                <th scope="col">As of</th>
                <th scope="col">Source</th>
              </tr>
            </thead>
            <tbody>
              {compsLines(q.data.data).map((r) => (
                <tr key={r.label}>
                  <td>{r.label}</td>
                  <td>{r.ticker}</td>
                  {MULTIPLES.map((m) => (
                    <td key={m}>{r[m]}</td>
                  ))}
                  <td>{r.asOf}</td>
                  <td>{r.source}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p style={{ margin: "2px 8px" }}>
            {q.data.data.peer_count === 0
              ? "No peers chosen. Peer selection is not in the page yet, so only the subject is shown."
              : `${q.data.data.peer_count} peers chosen.`}
          </p>
        </>
      )}
    </Panel>
  );
}
