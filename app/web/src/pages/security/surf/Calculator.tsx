import { fromWire } from "../../../api/val";
// Option Calculator (SEC-SURF.md, Bottom row). The browser computes nothing: the outputs are the
// API's Val values from POST /api/options/price, debounced 300 ms after the last edit.
import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";

import type { Val } from "../../../api/val";
import { FormField, Panel, UnavailableState, ValueCell } from "../../../design";
import { greek, price } from "../../../format";
import { postJson } from "../shared/request";
import type { PriceResponse } from "../shared/types";

export interface CalcInputs {
  type: string;
  model: string;
  spot: string;
  strike: string;
  days: string;
  vol: string;
  rate: string;
}

export const EMPTY_INPUTS: CalcInputs = { type: "call", model: "bs", spot: "", strike: "", days: "", vol: "", rate: "" };

const TYPE_OPTIONS = [
  { value: "call", label: "Call" },
  { value: "put", label: "Put" },
];
const MODEL_OPTIONS = [
  { value: "bs", label: "European BS" },
  { value: "crr", label: "American CRR" },
];

/** The payload needs every input; until then the calculator asks for them and sends nothing. */
export function isComplete(i: CalcInputs): boolean {
  return i.spot !== "" && i.strike !== "" && i.days !== "" && i.vol !== "" && i.rate !== "";
}

export function Calculator() {
  const [inputs, setInputs] = useState<CalcInputs>(EMPTY_INPUTS);
  const [debounced, setDebounced] = useState<CalcInputs>(EMPTY_INPUTS);
  useEffect(() => {
    const t = setTimeout(() => setDebounced(inputs), 300);
    return () => clearTimeout(t);
  }, [inputs]);
  const ready = isComplete(debounced);
  const query = useQuery<PriceResponse, Error>({
    queryKey: ["surface", "calc", debounced],
    enabled: ready,
    queryFn: () => postJson<PriceResponse>("/api/options/price", debounced),
    retry: false,
  });
  const set = (k: keyof CalcInputs) => (v: string) => setInputs((prev) => ({ ...prev, [k]: v }));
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
    <Panel title="Option Calculator · European BS / American CRR ▾" flex="2 1 380px" state={{ kind: "default" }}>
      <div style={{ display: "grid", gap: "4px", padding: "4px 8px" }}>
        <FormField n={71} label="Type" name="type" type="select" value={inputs.type} onChange={set("type")} options={TYPE_OPTIONS} />
        <FormField n={72} label="Model" name="model" type="select" value={inputs.model} onChange={set("model")} options={MODEL_OPTIONS} />
        <FormField n={73} label="Spot" name="spot" type="decimal" value={inputs.spot} onChange={set("spot")} />
        <FormField n={74} label="Strike" name="strike" type="decimal" value={inputs.strike} onChange={set("strike")} />
        <FormField n={75} label="Days" name="days" type="decimal" value={inputs.days} onChange={set("days")} />
        <FormField n={76} label="Vol (%)" name="vol" type="decimal" value={inputs.vol} onChange={set("vol")} />
        <FormField n={77} label="Rate (%)" name="rate" type="decimal" value={inputs.rate} onChange={set("rate")} hint="prefilled from the curve at expiry when available" />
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
