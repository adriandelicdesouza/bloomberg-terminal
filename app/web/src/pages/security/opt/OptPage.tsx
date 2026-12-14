// OPT / 2 / C from SURF: the option chain (docs/spec/frontend/pages/SEC-OPT.md).
// Every value is a Val from the API. The browser formats and sorts; it computes nothing.
import { useEffect, useMemo, useRef, useState } from "react";
import { fromWire } from "../../../api/val";

import type { PageProps } from "../../../codes/registry";
import { DataTable, Panel, type Column, type PanelState } from "../../../design";
import { signOf } from "../../../design/ValueCell";
import { count, greek, ivPct, price } from "../../../format";
import type { Val } from "../../../api/val";
import { mapVal } from "../common";
import { cssVar, z } from "../../../theme/tokens";
import type { Command, RouteCtx } from "../../../codes/route";
import { useQueryParam, useRowNumbers, useShellApi } from "../../../shell/context";
import { getParam, secId } from "../shared/query";
import { enc, useApi } from "../shared/request";
import { requestState, text } from "../shared/state";
import type { ExpiriesResponse, InputRow, SummaryRow } from "../shared/types";
import { expiryCache } from "./expiries";
import { parseBand, type BandChainResponse, type BandChainRow } from "./band";
import { BandControls } from "./BandControls";
import { ContractDetailPanel } from "./ContractDetail";
import { DisparitiesPanel, type DisparitiesResponse } from "./DisparitiesPanel";
import { suggestedSide, trdRoute, wireStr } from "./tradeLink";

type ChainRow = BandChainRow;
type ChainResponse = BandChainResponse;

/** MM/DD/YY from an ISO date (string split only, no Date maths). */
export function shortDate(iso: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  return m ? `${m[2]}/${m[3]}/${(m[1] ?? "").slice(2)}` : iso;
}

const signed = (fmt: (s: string) => string) => (s: string) => (signOf(s) > 0 ? `+${fmt(s)}` : fmt(s));

/** The typed command for a chain row (its 31-93 number). A click dispatches the same string, never a link. */
export function chainRowCommand(numberOf: (label: string) => number | undefined): (label: string) => string | undefined {
  return (label) => {
    const n = numberOf(label);
    return n === undefined ? undefined : String(n);
  };
}

export function chainColumns(
  numberOf: (label: string) => number | undefined = () => undefined,
  onSelect?: (contractId: string) => void,
  onTrade?: (route: RouteCtx) => void,
): Column<ChainRow>[] {
  const command = chainRowCommand(numberOf);
  const detail: Column<ChainRow>[] = onSelect
    ? [
        {
          key: "detail",
          label: "Detail",
          field: (r) => text(r.contract_id != null ? String(r.contract_id) : ""),
          format: (s) => s,
          colour: "none",
          sortable: false,
          render: (r) =>
            r.contract_id != null ? (
              <button type="button" aria-label={`Open contract ${r.label}`} onClick={() => onSelect(String(r.contract_id))}>
                DES
              </button>
            ) : (
              <>n/a</>
            ),
        },
      ]
    : [];
  const trade: Column<ChainRow>[] = onTrade
    ? [
        {
          key: "trade",
          label: "Trade",
          field: (r) => text(r.occ_symbol ?? ""),
          format: (s) => s,
          colour: "none",
          sortable: false,
          render: (r) => {
            const occ = r.occ_symbol;
            if (!occ) return <>n/a</>;
            const mid = wireStr(r.mid);
            const model = wireStr(r.model);
            const gap = wireStr(r.gap);
            const side = suggestedSide({ gap, mid, model });
            return (
              <button type="button" aria-label={`Trade ${r.label}`} onClick={() => onTrade(trdRoute({ instrument: occ, side, price: mid }))}>
                TRD
              </button>
            );
          },
        },
      ]
    : [];
  return [
    { key: "label", label: "Strike", field: (r) => text(r.label), format: (s) => s, align: "left", colour: "none", command: (r) => command(r.label) ?? "" },
    { key: "bid", label: "Bid", field: (r) => fromWire(r.bid), format: price },
    { key: "ask", label: "Ask", field: (r) => fromWire(r.ask), format: price },
    { key: "mid", label: "Mid", field: (r) => fromWire(r.mid), format: price },
    { key: "model", label: "Model", field: (r) => fromWire(r.model), format: price },
    { key: "iv", label: "IV", field: (r) => fromWire(r.iv), format: (s) => ivPct(s) },
    { key: "gap", label: "Gap", field: (r) => fromWire(r.gap), format: signed(price), colour: "sign", sortable: true, sortAs: "decimal" },
    { key: "delta", label: "Delta", field: (r) => fromWire(r.delta), format: (s) => greek(s, 2, true) },
    { key: "gamma", label: "Gamma", field: (r) => fromWire(r.gamma), format: (s) => greek(s, 3) },
    { key: "theta", label: "Theta", field: (r) => fromWire(r.theta), format: (s) => greek(s, 2, true) },
    { key: "vega", label: "Vega", field: (r) => fromWire(r.vega), format: (s) => greek(s, 2) },
    { key: "quote", label: "Quote", field: (r) => fromWire(r.quote_status), format: (s) => s, colour: "none" },
    ...detail,
    ...trade,
  ];
}

export const CHAIN_MENU = [{ label: "Calls / Puts / Both", command: "C" }];

/** Stacked sticky offsets for the options page: frozen top, then expiry selector, then chain title. */
const OPT_PANEL_TOP = "calc(var(--frozen-h, 0px) + var(--opt-expiry-h, 0px))";
const OPT_TABLE_TOP = "calc(var(--frozen-h, 0px) + var(--opt-expiry-h, 0px) + var(--opt-panel-h, 0px))";

export function ChainPanel({
  state,
  title,
  sec,
  rows,
  onSelect,
  onTrade,
}: {
  state: PanelState;
  title: string;
  sec: string;
  rows: ChainRow[];
  onSelect?: (contractId: string) => void;
  onTrade?: (route: RouteCtx) => void;
}) {
  const numberOf = (label: string) => {
    const i = rows.findIndex((r) => r.label === label);
    return i < 0 ? undefined : 31 + i;
  };
  return (
    <Panel title={title} menu={CHAIN_MENU} state={state} flex="3 1 640px" stickyTop={OPT_PANEL_TOP}>
      {state.kind === "default" && (
        <DataTable columns={chainColumns(numberOf, onSelect, onTrade)} rows={rows} caption="Option chain" rowNumberStart={31} stickyTop={OPT_TABLE_TOP} emptyMessage={`No listed options for ${sec}`} />
      )}
    </Panel>
  );
}

export function ModelInputsPanel({ state, inputs }: { state: PanelState; inputs: InputRow[] }) {
  const columns: Column<InputRow>[] = [
    { key: "label", label: "Input", field: (r) => text(r.label), format: (s) => s, align: "left", colour: "none" },
    { key: "value", label: "Value", field: (r) => fromWire(r.value), format: (s) => s },
    { key: "source", label: "Source", field: (r) => text(r.source ?? ""), format: (s) => s, align: "left", colour: "none" },
    { key: "as_of", label: "As of", field: (r) => text(r.as_of ?? ""), format: (s) => s, align: "left", colour: "none" },
  ];
  return (
    <Panel title="Model Inputs ▾" state={state} flex="1 1 320px">
      {state.kind === "default" && <DataTable columns={columns} rows={inputs} caption="Model inputs" rowNumberStart={11} />}
    </Panel>
  );
}

/** Gaps are dollar amounts (2 dp); contract counts are whole numbers. Anything else prints as sent. */
function summaryFormat(label: string): (s: string) => string {
  if (/gap/i.test(label)) return price;
  if (/contracts|rejected/i.test(label)) return count;
  return (s) => s;
}

export function SummaryPanel({ state, rows }: { state: PanelState; rows: SummaryRow[] }) {
  const columns: Column<SummaryRow>[] = [
    { key: "label", label: "Measure", field: (r) => text(r.label), format: (s) => s, align: "left", colour: "none" },
    { key: "value", label: "Value", field: (r) => mapVal(fromWire(r.value) as Val<string>, summaryFormat(r.label)), format: (s) => s },
  ];
  return (
    <Panel title="Model vs Market Summary ▾" state={state} flex="1 1 320px">
      {state.kind === "default" && <DataTable columns={columns} rows={rows} caption="Model vs market summary" rowNumberStart={21} />}
    </Panel>
  );
}

export function ExpirySelect({ expiries, value, onChange }: { expiries: ExpiriesResponse; value: string; onChange: (v: string) => void }) {
  return (
    <label style={{ fontSize: "12px" }}>
      Expiry{" "}
      <select aria-label="Expiry" value={value} onChange={(e) => onChange(e.target.value)} style={{ font: "inherit" }}>
        {expiries.expiries.map((x) => (
          <option key={x.date} value={x.date}>
            {shortDate(x.date)} ({x.days}d){x.listed ? "" : " not listed"}
          </option>
        ))}
      </select>
    </label>
  );
}

/** Panel state for the chain: loading until both requests settle, then the first failure or the data. */
export function chainPanelState(expiries: ReturnType<typeof useApi<ExpiriesResponse>>, chain: ReturnType<typeof useApi<ChainResponse>>, hasExpiry: boolean): PanelState {
  if (expiries.isError) return requestState(expiries) ?? { kind: "loading" };
  if (!hasExpiry) return expiries.data && expiries.data.expiries.length === 0 ? { kind: "empty", message: "No listed options" } : { kind: "loading" };
  if (chain.isError) return requestState(chain) ?? { kind: "loading" };
  if (!chain.data) return { kind: "loading" };
  return { kind: "default" };
}

export default function OptPage({ route }: PageProps) {
  const sec = secId(route);
  const { go } = useShellApi();
  const handleTrade = go ? (r: RouteCtx) => go(r) : undefined;
  const [expiryParam, setExpiry] = useQueryParam("expiry", "");
  const expiries = useApi<ExpiriesResponse>(["options", sec, "expiries"], sec ? `/api/options/${enc(sec)}/expiries` : null);
  const dates = expiries.data?.expiries.map((e) => e.date) ?? [];
  const dateKey = dates.join("|");
  useEffect(() => {
    expiryCache.dates = dates;
    // eslint-disable-next-line react-hooks/exhaustive-deps -- keyed on the joined list
  }, [dateKey]);
  const expiry = expiryParam || dates[0] || "";
  const type = getParam(route, "type") ?? "both";
  const [bandParam, setBand] = useQueryParam("band", "p90");
  const band = parseBand(bandParam);
  const [contractId, setContractId] = useState<string | null>(null);
  const chain = useApi<ChainResponse>(
    ["options", sec, "chain", expiry, type, band],
    sec && expiry ? `/api/options/${enc(sec)}/chain?expiry=${enc(expiry)}&side=${type}&model=crr&band=${band}` : null,
  );
  const disparities = useApi<DisparitiesResponse>(
    ["options", sec, "disparities"],
    sec ? `/api/options/${enc(sec)}/disparities` : null,
  );
  const disparitiesState: PanelState =
    requestState(disparities) ??
    (disparities.data?.status === "unavailable"
      ? { kind: "unavailable", reason: disparities.data.reason ?? `No disparities for ${sec}` }
      : disparities.data
        ? { kind: "default" }
        : { kind: "loading" });
  const chosen = expiries.data?.expiries.find((e) => e.date === expiry);
  const title = `Chain ${shortDate(expiry)}${chosen ? ` (${chosen.days}d)` : ""} - Model vs Market ▾`;
  const state = chainPanelState(expiries, chain, expiry !== "");
  const data = chain.data;
  const chainRows = useMemo(() => data?.rows ?? [], [data]);
  // Typing 31-NN opens that contract on SURF with the calculator prefilled (the same route as the strike link).
  const rowCommands = useMemo(() => {
    const out: Record<number, Command> = {};
    chainRows.forEach((r, i) => {
      out[31 + i] = { kind: "nav", route: { kind: "security", sec, func: "SURF", query: `calc=${encodeURIComponent(r.label)}&expiry=${encodeURIComponent(expiry)}` } } as Command;
    });
    return out;
  }, [chainRows, sec, expiry]);
  useRowNumbers(rowCommands);
  // The expiry selector and the chain title freeze under the top of the terminal. Each
  // measures its own height, so the title and the table header stack under what is above them.
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = root.current;
    if (!el || typeof ResizeObserver === "undefined") return undefined;
    const measure = () => {
      const expiryEl = el.querySelector<HTMLElement>("[data-opt-expiry]");
      const panelEl = el.querySelector<HTMLElement>("[data-panel-header]");
      el.style.setProperty("--opt-expiry-h", `${expiryEl?.offsetHeight ?? 0}px`);
      el.style.setProperty("--opt-panel-h", `${panelEl?.offsetHeight ?? 0}px`);
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [expiries.data]);
  return (
    <div ref={root}>
      {expiries.data && expiries.data.expiries.length > 0 && (
        <div
          data-opt-expiry=""
          style={{ padding: "2px 8px", position: "sticky", top: "var(--frozen-h, 0px)", zIndex: z.sticky, background: cssVar("bg.base") }}
        >
          <ExpirySelect expiries={expiries.data} value={expiry} onChange={setExpiry} />
          <BandControls
            band={band}
            meta={data?.band_meta}
            onChange={(b) => {
              setContractId(null);
              setBand(b);
            }}
          />
        </div>
      )}
      <div style={{ display: "flex", flexWrap: "wrap", gap: "8px", padding: "0 8px" }}>
        <ChainPanel state={state} title={title} sec={sec} rows={data?.rows ?? []} onSelect={setContractId} onTrade={handleTrade} />
        <div style={{ display: "flex", flex: "1 1 320px", flexDirection: "column", gap: "8px" }}>
          <ModelInputsPanel state={state} inputs={data?.inputs ?? []} />
          <SummaryPanel state={state} rows={data?.summary ?? []} />
        </div>
        {contractId && <ContractDetailPanel contractId={contractId} onClose={() => setContractId(null)} onTrade={handleTrade} />}
        <DisparitiesPanel state={disparitiesState} sec={sec} rows={disparities.data?.rows ?? []} onSelect={setContractId} onTrade={handleTrade} />
      </div>
    </div>
  );
}
