// Comparable companies on the VAL page (#719, #744). Reads /api/comps/{id}: the subject's and the
// saved peers' trading multiples from annual 10-K inputs, summary statistics, and the comps-vs-DCF
// bridge. Peers are picked inline and saved with PUT /api/comps/{id}/peers. The browser only
// formats the strings the API sends: every implied value and percentage is computed in Python.
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { apiFetch } from "../../../api/client";
import { Panel, type PanelState } from "../../../design";
import { loadedState, useLoaded } from "../../shared/apiData";

export const MULTIPLES = ["EV/EBITDA", "P/E", "EV/Sales"] as const;
export const STAT_KEYS = ["median", "mean", "p25", "p75"] as const;
export const MAX_PEERS = 50;

export type MultipleOut = { status: "ok"; value: string } | { status: "unavailable"; reason: string };

export type CompsRowOut = {
  ticker: string;
  source: string;
  as_of: string | null;
  status: "ok" | "unavailable";
  multiples: Record<string, MultipleOut>;
};

export type DcfRef =
  | { status: "ok"; fair_value: string; p10: string | null; p90: string | null; source: string; as_of: string }
  | { status: "unavailable"; reason: string };

export type ImpliedOut =
  | { status: "ok"; count: number; p25: string; median: string; p75: string; median_vs_dcf_pct?: string | null }
  | { status: "unavailable"; count: number; reason: string };

export type BridgeOut = { dcf: DcfRef; implied: Record<string, ImpliedOut> };

export type CompsBody = {
  subject: CompsRowOut;
  peers: Record<string, CompsRowOut>;
  peer_ids: number[];
  peer_source?: "saved" | "query";
  stats: Record<string, Record<string, string | number | null>>;
  peer_count: number;
  bridge?: BridgeOut;
};

export type CompsLine = {
  key: string;
  label: string;
  peerId: number | null;
  ticker: string;
  source: string;
  asOf: string;
} & Record<(typeof MULTIPLES)[number], string>;

/** One printed line per multiple set. A missing value prints its reason, never a zero. */
export function multipleText(m: MultipleOut | undefined): string {
  if (!m) return "Unavailable";
  return m.status === "ok" ? `${m.value}x` : `Unavailable (${m.reason})`;
}

function line(key: string, label: string, peerId: number | null, r: CompsRowOut): CompsLine {
  return {
    key,
    label,
    peerId,
    ticker: r.ticker,
    source: r.source,
    asOf: r.as_of ?? "—",
    "EV/EBITDA": multipleText(r.multiples["EV/EBITDA"]),
    "P/E": multipleText(r.multiples["P/E"]),
    "EV/Sales": multipleText(r.multiples["EV/Sales"]),
  };
}

/** The subject row followed by one row per saved peer, in saved order. Pure, so it is testable. */
export function compsLines(body: CompsBody): CompsLine[] {
  const rows = [line("subject", "Subject", null, body.subject)];
  for (const id of body.peer_ids ?? []) {
    const p = body.peers[String(id)];
    if (p) rows.push(line(`peer-${id}`, "Peer", id, p));
  }
  return rows;
}

export type StatsLine = { stat: (typeof STAT_KEYS)[number]; values: Record<(typeof MULTIPLES)[number], string>; counts: string };

const STAT_LABEL: Record<(typeof STAT_KEYS)[number], string> = { median: "Median", mean: "Mean", p25: "25th pct", p75: "75th pct" };
export const statLabel = (s: (typeof STAT_KEYS)[number]): string => STAT_LABEL[s];

/** Median, mean, p25 and p75 per multiple. A statistic with no peers prints as unavailable. */
export function statsLines(body: CompsBody): StatsLine[] {
  return STAT_KEYS.map((stat) => {
    const values = {} as Record<(typeof MULTIPLES)[number], string>;
    for (const m of MULTIPLES) {
      const v = body.stats[m]?.[stat];
      values[m] = v === null || v === undefined ? "Unavailable" : `${v}x`;
    }
    const counts = MULTIPLES.map((m) => `${m} n=${body.stats[m]?.count ?? 0}`).join(", ");
    return { stat, values, counts };
  });
}

export type BridgeLine = { multiple: string; text: string; low: string; mid: string; high: string; vsDcf: string };

/** Implied value per share at the peer p25 / median / p75, and the median against the DCF fair value. */
export function bridgeLines(b: BridgeOut): BridgeLine[] {
  return MULTIPLES.map((multiple) => {
    const i = b.implied[multiple];
    if (!i || i.status !== "ok") {
      const reason = i && i.status === "unavailable" ? i.reason : "no data";
      return { multiple, text: `Unavailable (${reason})`, low: "—", mid: "—", high: "—", vsDcf: "—" };
    }
    const pct = i.median_vs_dcf_pct;
    return {
      multiple,
      text: `n=${i.count}`,
      low: i.p25,
      mid: i.median,
      high: i.p75,
      vsDcf: pct === null || pct === undefined ? "—" : `${pct.startsWith("-") ? "" : "+"}${pct}%`,
    };
  });
}

/** The DCF reference line. Unavailable keeps its reason. */
export function dcfText(d: DcfRef): string {
  if (d.status !== "ok") return `DCF unavailable (${d.reason})`;
  const band = d.p10 !== null && d.p90 !== null ? `, belief band ${d.p10} to ${d.p90}` : ", belief band unavailable";
  return `DCF fair value ${d.fair_value}${band} (${d.source}, ${d.as_of})`;
}

/** The ids to save after adding or removing one peer. The subject and duplicates are refused. */
export function nextPeerIds(current: number[], subjectId: number, change: { add?: number; remove?: number }): number[] {
  let next = current.filter((id) => id !== change.remove);
  if (change.add !== undefined && change.add !== subjectId && !next.includes(change.add) && next.length < MAX_PEERS) {
    next = [...next, change.add];
  }
  return next;
}

type Found = { id: number; display_symbol: string; name: string; kind: string };

const STALE = 60 * 1000;

async function searchInstruments(q: string, signal: AbortSignal): Promise<Found[]> {
  try {
    const res = await fetch(`/api/instruments?${new URLSearchParams({ q, kind: "equity", limit: "10" })}`, { signal });
    if (!res.ok) return [];
    const body = (await res.json()) as { items?: Found[] };
    return body.items ?? [];
  } catch {
    return [];
  }
}

function PeerPicker({ instrumentId, current, onChange }: { instrumentId: number; current: number[]; onChange: (ids: number[]) => Promise<void> }) {
  const [text, setText] = useState("");
  const [found, setFound] = useState<Found[]>([]);
  const q = text.trim();
  useEffect(() => {
    if (q.length < 2) return undefined;
    const ctl = new AbortController();
    const t = setTimeout(() => {
      void searchInstruments(q, ctl.signal).then((items) => {
        if (!ctl.signal.aborted) setFound(items);
      });
    }, 200);
    return () => {
      clearTimeout(t);
      ctl.abort();
    };
  }, [q]);
  const shown = q.length < 2 ? [] : found.filter((f) => f.id !== instrumentId && !current.includes(f.id));
  return (
    <div style={{ margin: "2px 8px" }}>
      <label>
        Add peer{" "}
        <input type="search" value={text} onChange={(e) => setText(e.target.value)} placeholder="ticker or name" />
      </label>
      {shown.length > 0 && (
        <ul aria-label="Peer search results" style={{ margin: 0, paddingLeft: 16 }}>
          {shown.map((f) => (
            <li key={f.id}>
              <button
                type="button"
                onClick={() => {
                  void onChange(nextPeerIds(current, instrumentId, { add: f.id })).then(() => {
                    setText("");
                    setFound([]);
                  });
                }}
              >
                Add {f.display_symbol}
              </button>{" "}
              {f.name}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function CompsPanel({ instrumentId }: { instrumentId: number }) {
  const q = useLoaded<CompsBody>(["comps", instrumentId], `/api/comps/${instrumentId}`, STALE);
  const queryClient = useQueryClient();
  const [message, setMessage] = useState("");
  const state: PanelState = loadedState(q);
  const peerIds = q.data?.kind === "ok" ? (q.data.data.peer_ids ?? []) : [];

  const save = async (ids: number[]): Promise<void> => {
    try {
      const res = await apiFetch(`/api/comps/${instrumentId}/peers`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ peer_ids: ids }),
      });
      setMessage(res.ok ? "Peer set saved" : `Peer set not saved (HTTP ${res.status})`);
      if (res.ok) await queryClient.invalidateQueries({ queryKey: ["comps", instrumentId] });
    } catch {
      setMessage("Peer set not saved (API unreachable)");
    }
  };

  return (
    <Panel title="Comparables ▾" state={state}>
      {q.data?.kind === "ok" && (
        <>
          <PeerPicker instrumentId={instrumentId} current={peerIds} onChange={save} />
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
                <th scope="col">
                  <span className="sr-only">Remove</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {compsLines(q.data.data).map((r) => (
                <tr key={r.key}>
                  <td>{r.label}</td>
                  <td>{r.ticker}</td>
                  {MULTIPLES.map((m) => (
                    <td key={m}>{r[m]}</td>
                  ))}
                  <td>{r.asOf}</td>
                  <td>{r.source}</td>
                  <td>
                    {r.peerId !== null && (
                      <button
                        type="button"
                        aria-label={`Remove ${r.ticker}`}
                        onClick={() => void save(nextPeerIds(peerIds, instrumentId, { remove: r.peerId ?? undefined }))}
                      >
                        Remove
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p style={{ margin: "2px 8px" }}>
            {q.data.data.peer_count === 0 ? "No peers chosen. Search above to add peers." : `${q.data.data.peer_count} peers chosen.`}
            {message && ` ${message}.`}
          </p>
          {q.data.data.peer_count > 0 && (
            <table>
              <caption>Peer summary</caption>
              <thead>
                <tr>
                  <th scope="col">Statistic</th>
                  {MULTIPLES.map((m) => (
                    <th key={m} scope="col">
                      {m}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {statsLines(q.data.data).map((s) => (
                  <tr key={s.stat}>
                    <td>{statLabel(s.stat)}</td>
                    {MULTIPLES.map((m) => (
                      <td key={m}>{s.values[m]}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {q.data.data.bridge && q.data.data.peer_count > 0 && (
            <>
              <table>
                <caption>Comps vs DCF, implied value per share</caption>
                <thead>
                  <tr>
                    <th scope="col">Multiple</th>
                    <th scope="col">Peers</th>
                    <th scope="col">25th pct</th>
                    <th scope="col">Median</th>
                    <th scope="col">75th pct</th>
                    <th scope="col">Median vs DCF</th>
                  </tr>
                </thead>
                <tbody>
                  {bridgeLines(q.data.data.bridge).map((b) => (
                    <tr key={b.multiple}>
                      <td>{b.multiple}</td>
                      <td>{b.text}</td>
                      <td>{b.low}</td>
                      <td>{b.mid}</td>
                      <td>{b.high}</td>
                      <td>{b.vsDcf}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p style={{ margin: "2px 8px" }}>{dcfText(q.data.data.bridge.dcf)}</p>
            </>
          )}
        </>
      )}
    </Panel>
  );
}
