import { fromWire } from "../../../api/val";
// Option Calculator (SEC-SURF.md, Bottom row). The browser computes nothing: the outputs are the
// API's Val values from POST /api/options/price, debounced 300 ms after the last edit.
import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";

import type { Val } from "../../../api/val";
import { FormField, Panel, UnavailableState, ValueCell } from "../../../design";
import { fractionToPct, greek, pctToFraction, price } from "../../../format";
import { cssVar } from "../../../theme/tokens";
import { enc, postJson, useApi } from "../shared/request";
import type { ChainResponse, PriceResponse } from "../shared/types";

export interface CalcInputs {
  type: string;
  model: string;
  spot: string;
  strike: string;
  days: string;
  vol: string;
  rate: string;
  /** "discrete" (schedule of days:amount) or "yield" (a yield in %). */
  divMode: string;
  dividends: string;
}

export const EMPTY_INPUTS: CalcInputs = { type: "call", model: "bs", spot: "", strike: "", days: "", vol: "", rate: "", divMode: "discrete", dividends: "" };

/** A chain contract label from OPT, such as 230C or 230P: strike and right only (the rest is not in the URL). */
export function prefillFromCalc(label: string | undefined): Partial<CalcInputs> {
  const m = /^(\d+(?:\.\d+)?)([CP])$/.exec((label ?? "").trim().toUpperCase());
  if (!m) return {};
  return { strike: m[1] ?? "", type: m[2] === "P" ? "put" : "call" };
}

const DIVIDEND_ITEM = /^\s*(\d+)\s*:\s*(\d+(?:\.\d+)?)\s*$/;

/** Parses "days:amount, days:amount" into the API's dividends list; no arithmetic, shape check only. */
export function parseDividends(text: string): { dividends: { days: string; amount: string }[] } | { error: string } {
  if (text.trim() === "") return { dividends: [] };
  const out: { days: string; amount: string }[] = [];
  for (const item of text.split(",")) {
    const m = DIVIDEND_ITEM.exec(item);
    if (!m) return { error: "Dividends: write each as days:amount, for example 30:0.24" };
    out.push({ days: m[1] ?? "", amount: m[2] ?? "" });
  }
  return { dividends: out };
}

/** The POST body. Discrete dividends and a yield are alternatives (the API refuses both). */
export type CalcBodyResult = { body: Record<string, unknown> } | { error: string };

export function calcBody(i: CalcInputs): CalcBodyResult {
  // Days go as the typed string: the API's int field accepts a digit string, and the browser parses nothing.
  // Vol, rate and yield are typed in percent; the API takes fractions. The shift is a decimal-point move.
  let base;
  try {
    base = { type: i.type, model: i.model, spot: i.spot, strike: i.strike, days: i.days, vol: pctToFraction(i.vol), rate: pctToFraction(i.rate) };
    if (i.divMode === "yield") return { body: i.dividends.trim() === "" ? base : { ...base, div_yield: pctToFraction(i.dividends.trim()) } };
  } catch {
    return { error: "Vol, rate and yield must be numbers in %" };
  }
  const d = parseDividends(i.dividends);
  if ("error" in d) return d;
  return { body: d.dividends.length ? { ...base, dividends: d.dividends } : base };
}

const TYPE_OPTIONS = [
  { value: "call", label: "Call" },
  { value: "put", label: "Put" },
];
const DIV_OPTIONS = [
  { value: "discrete", label: "Discrete schedule" },
  { value: "yield", label: "Yield %" },
];
const MODEL_OPTIONS = [
  { value: "bs", label: "European BS" },
  { value: "crr", label: "American CRR" },
];

/** The payload needs every input; until then the calculator asks for them and sends nothing. */
export function isComplete(i: CalcInputs): boolean {
  return i.spot !== "" && i.strike !== "" && i.days !== "" && i.vol !== "" && i.rate !== "";
}

/** The caller keys this by the ?calc= value, so a new contract from OPT starts the form from its prefill. */
/** Spot, days, rate and the contract's IV from the stored chain, in the form's units (vol and rate in %). */
export function prefillFromChain(chain: ChainResponse | undefined, label: string | undefined): Partial<CalcInputs> {
  if (!chain || chain.status !== "ok") return {};
  const out: Partial<CalcInputs> = {};
  const input = (l: string) => {
    const v = fromWire(chain.inputs.find((r) => r.label === l)?.value);
    return v.status === "ok" ? String(v.value) : null;
  };
  const spot = input("Spot (parity-aligned)");
  const days = input("Days");
  const rate = input("Rate (curve to expiry)");
  const iv = chain.rows.find((r) => r.label === (label ?? "").trim().toUpperCase());
  const ivV = iv ? fromWire(iv.iv) : null;
  if (spot) out.spot = spot;
  if (days) out.days = days;
  if (rate) out.rate = fractionToPct(rate);
  if (ivV && ivV.status === "ok") out.vol = fractionToPct(String(ivV.value));
  return out;
}

export function Calculator({ calc, sec, expiry }: { calc?: string; sec?: string; expiry?: string }) {
  // What the user typed; the chain prefill sits underneath it and typed values win.
  const [typed, setTyped] = useState<Partial<CalcInputs>>(() => prefillFromCalc(calc));
  const chain = useApi<ChainResponse>(["surface", "calc-chain", sec, expiry], calc && sec && expiry ? `/api/options/${enc(sec)}/chain?expiry=${enc(expiry)}` : null);
  const inputs = useMemo<CalcInputs>(() => ({ ...EMPTY_INPUTS, ...prefillFromChain(chain.data, calc), ...typed }), [chain.data, calc, typed]);
  const [debounced, setDebounced] = useState<CalcInputs>(inputs);
  const [notice, setNotice] = useState<string | null>(null);
  useEffect(() => {
    const t = setTimeout(() => setDebounced(inputs), 300);
    return () => clearTimeout(t);
  }, [inputs]);
  const ready = isComplete(debounced);
  const body = useMemo(() => calcBody(debounced), [debounced]);
  const bodyError = "error" in body ? body.error : null;
  const payload = "body" in body ? body.body : null;
  const query = useQuery<PriceResponse, Error>({
    queryKey: ["surface", "calc", debounced],
    enabled: ready && payload !== null,
    queryFn: () => postJson<PriceResponse>("/api/options/price", payload),
    retry: false,
  });
  const set = (k: keyof CalcInputs) => (v: string) => setTyped((prev) => ({ ...prev, [k]: v }));
  const outputs: { label: string; unit: string; field: keyof PriceResponse; format: (s: string) => string }[] = [
    { label: "Model price", unit: "per unit", field: "price", format: price },
    { label: "Delta", unit: "per unit", field: "delta", format: (s) => greek(s, 4, true) },
    { label: "Gamma", unit: "per unit", field: "gamma", format: (s) => greek(s, 4) },
    { label: "Theta", unit: "per day", field: "theta", format: (s) => greek(s, 4, true) },
    { label: "Vega", unit: "per vol pt", field: "vega", format: (s) => greek(s, 4) },
    { label: "Rho", unit: "per rate pt", field: "rho", format: (s) => greek(s, 4, true) },
  ];
  const fail = query.isError ? (query.error as Error).message : null;
  return (
    <Panel
      title="Option Calculator · European BS / American CRR ▾"
      flex="2 1 380px"
      state={{ kind: "default" }}
      menu={[
        { label: "European BS", onSelect: () => set("model")("bs") },
        { label: "American CRR", onSelect: () => set("model")("crr") },
        { label: "Reset to hover point", onSelect: () => setNotice("No hover point yet: SURF 3.2 (the surface) is not built") },
      ]}
    >
      <div style={{ display: "grid", gap: "4px", padding: "4px 8px" }}>
        <FormField n={71} label="Type" name="type" type="select" value={inputs.type} onChange={set("type")} options={TYPE_OPTIONS} />
        <FormField n={72} label="Model" name="model" type="select" value={inputs.model} onChange={set("model")} options={MODEL_OPTIONS} />
        <FormField n={73} label="Spot" name="spot" type="decimal" value={inputs.spot} onChange={set("spot")} />
        <FormField n={74} label="Strike" name="strike" type="decimal" value={inputs.strike} onChange={set("strike")} />
        <FormField n={75} label="Days" name="days" type="decimal" value={inputs.days} onChange={set("days")} />
        <FormField n={76} label="Vol (%)" name="vol" type="decimal" value={inputs.vol} onChange={set("vol")} />
        <FormField n={77} label="Rate (%)" name="rate" type="decimal" value={inputs.rate} onChange={set("rate")} hint="prefilled from the curve at expiry when available" />
        <FormField
          n={78}
          label="Dividends"
          name="dividends"
          type="text"
          value={inputs.dividends}
          onChange={set("dividends")}
          hint={inputs.divMode === "yield" ? "yield in %, used instead of a schedule" : "none by default; schedule as days:amount, for example 30:0.24, 120:0.24"}
          error={bodyError ?? undefined}
        />
        <label style={{ fontSize: "12px" }}>
          Dividend form{" "}
          <select aria-label="Dividend form" value={inputs.divMode} onChange={(e) => set("divMode")(e.target.value)} style={{ font: "inherit" }}>
            {DIV_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </label>
        {notice && <p style={{ margin: "2px 8px", color: cssVar("text.muted") }}>{notice}</p>}
      </div>
      {!ready ? (
        <p style={{ margin: "2px 8px" }}>Enter spot, strike, days, vol and rate to price.</p>
      ) : fail ? (
        <UnavailableState reason={fail} />
      ) : (
        <table style={{ width: "100%" }}>
          <caption className="sr-only">Calculator outputs</caption>
          <tbody>
            {outputs.map((o, i) => {
              const v: Val<string> | undefined = query.data && o.field !== "status" ? fromWire(query.data[o.field]) : undefined;
              return (
                <tr key={o.label}>
                  <th scope="row" style={{ textAlign: "left", fontWeight: 400 }}>
                    {`${79 + i}) ${o.label}`}
                  </th>
                  <td>{v ? <ValueCell value={v} format={o.format} /> : "Loading…"}</td>
                  <td>{o.unit}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      <UnavailableState variant="not_free" reason="Options flow (sweeps, blocks) needs paid trade prints." />
    </Panel>
  );
}
