// TRD: Trades and Orders (docs/spec/frontend/pages/TRD.md). Writes are confirmed, never optimistic.
// Proposed routes (owned by #112 and #102): /api/trades, /api/instruments/resolve, /api/fx/rate, /api/auth/whoami.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { ApiError, apiFetch, getJson, TOKEN_KEY } from "../../api/client";
import type { Val } from "../../api/val";
import { Banner, DataTable, FormField, Panel, type Column, type PanelState } from "../../design";
import { money } from "../../format";
import { cssVar } from "../../theme/tokens";
import { useFieldNumbers } from "../../shell/context";
import type { ResolveMatch, ResolveResponse } from "../../api/schema.gen";
import { asVal, queryState } from "../shared/data";

export interface TradeRow {
  id: string;
  trade_date: string;
  side: "BUY" | "SELL";
  display_name: string;
  instrument_id: string;
  qty: string;
  price: string;
  currency: string;
  fx_usd: Val<string>;
  value_usd: Val<string>;
  status: string;
  order_id: string | null;
}

/**
 * PROPOSED: GET /api/trades is untyped in schema.gen.ts. The item fields are what the route returns today
 * (app/api/routers/trades.py). Market value and order fields are not in that response, so they show unavailable.
 */
export interface TradeItem {
  id: number;
  account: string;
  instrument_id: number;
  side: "buy" | "sell" | "sell_short" | "buy_to_cover";
  quantity: string;
  price: string;
  fees: string | null;
  currency: string | null;
  trade_date: string;
  settle_date: string | null;
  fx_to_usd: string | null;
  fx_source: string | null;
  note: string | null;
}
export interface TradesBody {
  status?: string;
  items: TradeItem[];
}
export interface TradesResponse {
  rows: TradeRow[];
  next: string | null;
}

const NOT_IN_ROUTE = (reason: string): Val<string> => ({ status: "unavailable", reason });

function toTradeRow(t: TradeItem): TradeRow {
  return {
    id: String(t.id),
    trade_date: t.trade_date,
    side: t.side === "buy" || t.side === "buy_to_cover" ? "BUY" : "SELL",
    display_name: `Instrument ${t.instrument_id}`,
    instrument_id: String(t.instrument_id),
    qty: t.quantity,
    price: t.price,
    currency: t.currency ?? "",
    fx_usd: t.fx_to_usd === null ? NOT_IN_ROUTE("no FX rate on this trade") : { status: "ok", value: t.fx_to_usd, source: t.fx_source ?? "", as_of: t.trade_date },
    value_usd: NOT_IN_ROUTE("not in /api/trades"),
    status: "booked",
    order_id: null,
  };
}

type InstrumentMatch = ResolveMatch;

export interface TradeForm {
  side: "BUY" | "SELL";
  instrument: string;
  qty: string;
  price: string;
  tp: string;
  sl: string;
  account_id: string;
  trade_date: string;
  currency: string;
  fx_usd: string;
  fees: string;
}

export type FieldErrors = Partial<Record<keyof TradeForm, string>>;

/** The form's numbered fields (the Book button is 7). */
const FIELD_NUMBER: Partial<Record<keyof TradeForm, number>> = { side: 1, instrument: 2, qty: 3, price: 4, tp: 5, sl: 6 };

export function torontoToday(now: Date = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "America/Toronto", year: "numeric", month: "2-digit", day: "2-digit" }).format(now);
}

export function emptyForm(today: string): TradeForm {
  return { side: "BUY", instrument: "", qty: "", price: "", tp: "", sl: "", account_id: "", trade_date: today, currency: "USD", fx_usd: "", fees: "0" };
}

/** Client checks only the required price (no back-dated fill). Everything else is validated by the server. */
export function clientErrors(f: TradeForm): FieldErrors {
  const e: FieldErrors = {};
  if (f.price.trim() === "") e.price = "Price is required: enter the fill price";
  return e;
}

/** Map a 422 body {detail: {fields: {...}}} to field errors; anything else gives a message only. */
export function serverErrors(body: unknown): FieldErrors {
  const fields = (body as { detail?: { fields?: Record<string, string> } } | null)?.detail?.fields ?? {};
  const out: FieldErrors = {};
  for (const [k, v] of Object.entries(fields)) out[k as keyof TradeForm] = v;
  return out;
}

const tradeColumns: Column<TradeRow>[] = [
  { key: "date", label: "Date", field: (r) => asVal(r.trade_date), format: (s) => s, align: "left", sortable: true, sortAs: "text" },
  { key: "side", label: "Side", field: (r) => asVal(r.side), format: (s) => s, sortable: true, sortAs: "text" },
  { key: "security", label: "Security", field: (r) => asVal(r.display_name), format: (s) => s, sortable: true, sortAs: "text" },
  { key: "qty", label: "Qty", field: (r) => asVal(r.qty), format: (s) => s },
  { key: "price", label: "Price", field: (r) => asVal(r.price), format: (s) => s },
  { key: "ccy", label: "Ccy", field: (r) => asVal(r.currency), format: (s) => s },
  { key: "fx", label: "FX to USD", field: (r) => r.fx_usd, format: (s) => s },
  { key: "usd", label: "USD Value", field: (r) => r.value_usd, format: (s) => money(s, 2), sortable: true },
  {
    key: "status",
    label: "Status",
    field: (r) => asVal(r.status),
    format: (s) => s,
    sortable: true,
    sortAs: "text",
    colour: "flag",
    flagColours: { tp_hit: "text.up", sl_hit: "text.down" },
  },
];

export function TradesPanel({ state, rows }: { state: PanelState; rows?: TradeRow[] }) {
  const [sort, setSort] = useState<{ key: string; dir: "asc" | "desc" }>({ key: "date", dir: "desc" });
  return (
    <Panel title="Trades and Orders ▾" state={state}>
      {rows && (
        <DataTable
          caption="Trades and orders"
          columns={tradeColumns}
          rows={rows}
          rowNumberStart={11}
          sort={sort}
          onSort={setSort}
          emptyMessage="No trades yet · fill the form above and press 7"
        />
      )}
    </Panel>
  );
}

export interface TradeFormViewProps {
  form: TradeForm;
  set: <K extends keyof TradeForm>(k: K, v: TradeForm[K]) => void;
  errors: FieldErrors;
  booking: boolean;
  readOnly: boolean;
  fxHint: string;
  resolved: string;
  message: string;
  onBook: () => void;
  onResolve: () => void;
}

/** The New Trade panel: fields 1-7 then the second line (docs/spec/frontend/pages/TRD.md). */
export function TradeFormView(p: TradeFormViewProps) {
  const { form, set, errors } = p;
  const disabled = p.booking || p.readOnly;
  return (
    <Panel title="New Trade ▾">
      <div style={{ display: "flex", flexDirection: "column", gap: "6px", padding: "4px 8px" }}>
        {p.readOnly && <Banner text="Read only: write token needed for changes" kind="problem" />}
        <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", alignItems: "flex-end" }}>
          <FormField n={1} label="Side" name="side" type="select" value={form.side} onChange={(v) => set("side", v as "BUY" | "SELL")} options={[{ value: "BUY", label: "BUY" }, { value: "SELL", label: "SELL" }]} error={errors.side} />
          <FormField n={2} label="Security" name="instrument" type="text" value={form.instrument} onChange={(v) => set("instrument", v)} onBlur={p.onResolve} error={errors.instrument} hint={p.resolved || undefined} />
          <FormField n={3} label="Qty" name="qty" type="decimal" value={form.qty} onChange={(v) => set("qty", v)} error={errors.qty} required />
          <FormField n={4} label="Price" name="price" type="decimal" value={form.price} onChange={(v) => set("price", v)} error={errors.price} required />
          <FormField n={5} label="Take Profit" name="tp" type="decimal" value={form.tp} onChange={(v) => set("tp", v)} error={errors.tp} />
          <FormField n={6} label="Stop Loss" name="sl" type="decimal" value={form.sl} onChange={(v) => set("sl", v)} error={errors.sl} />
          <button type="button" data-field={7} data-cmd="7" disabled={disabled} aria-disabled={disabled || undefined} onClick={p.onBook}>
            {p.booking ? "Booking…" : "7) Book"}
          </button>
        </div>
        <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", alignItems: "flex-end", color: cssVar("text.label") }}>
          <FormField n={0} label="Account" name="account_id" type="text" value={form.account_id} onChange={(v) => set("account_id", v)} error={errors.account_id} />
          <FormField n={0} label="Trade date" name="trade_date" type="date" value={form.trade_date} onChange={(v) => set("trade_date", v)} error={errors.trade_date} />
          <FormField n={0} label="Ccy" name="currency" type="text" value={form.currency} onChange={(v) => set("currency", v)} error={errors.currency} />
          <FormField n={0} label="FX to USD" name="fx_usd" type="decimal" value={form.fx_usd} onChange={(v) => set("fx_usd", v)} error={errors.fx_usd} hint={p.fxHint || undefined} />
          <FormField n={0} label="Fees" name="fees" type="decimal" value={form.fees} onChange={(v) => set("fees", v)} error={errors.fees} />
        </div>
        <p role="status" style={{ margin: 0, color: cssVar(p.message.startsWith("Trade") ? "text.value" : "text.message") }}>
          {p.message}
        </p>
      </div>
    </Panel>
  );
}

export function TrdPage() {
  const queryClient = useQueryClient();
  const today = torontoToday();
  const [form, setForm] = useState<TradeForm>(() => emptyForm(today));
  const [errors, setErrors] = useState<FieldErrors>({});
  const [booking, setBooking] = useState(false);
  const inFlight = useRef(false);
  const [message, setMessage] = useState("");
  const [resolved, setResolved] = useState("");
  const [resolvedId, setResolvedId] = useState<number | null>(null);

  const who = useQuery({
    queryKey: ["whoami"],
    queryFn: async () => {
      const res = await fetch("/api/auth/whoami", { headers: { Accept: "application/json" } });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      return (await res.json()) as { access: string };
    },
    retry: false,
  });
  const hasToken = (() => {
    try {
      return localStorage.getItem(TOKEN_KEY) !== null;
    } catch {
      return false;
    }
  })();
  const readOnly = who.data?.access === "tunnel" && !hasToken;

  const trades = useQuery({
    queryKey: ["trades"],
    queryFn: async (): Promise<TradesResponse> => {
      const body = await getJson<TradesBody>("/api/trades?limit=200");
      return { rows: body.items.map(toTradeRow), next: null };
    },
    staleTime: 0,
    refetchOnMount: "always",
  });

  const fxRate = useQuery({
    queryKey: ["fx", "rate", form.currency, form.trade_date],
    queryFn: () => getJson<Val<string>>(`/api/fx/rate?ccy=${encodeURIComponent(form.currency)}&date=${encodeURIComponent(form.trade_date)}`),
    enabled: form.currency !== "" && form.trade_date !== "",
    retry: false,
  });
  // The FX field shows the user's value, or the API's rate until the user types one.
  const fxValue = form.fx_usd !== "" ? form.fx_usd : fxRate.data?.status === "ok" ? fxRate.data.value : "";
  const fxHint = fxRate.data === undefined ? "" : fxRate.data.status === "ok" ? `${fxRate.data.source} ${fxRate.data.as_of}` : `FX: ${fxRate.data.reason}`;

  useFieldNumbers([1, 2, 3, 4, 5, 6, 7]);

  const set = <K extends keyof TradeForm>(k: K, v: TradeForm[K]) => setForm((f) => ({ ...f, [k]: v }));

  const resolve = async () => {
    const q = form.instrument.trim();
    if (!q) return setResolved("");
    try {
      const body = await getJson<ResolveResponse>(`/api/instruments/resolve?q=${encodeURIComponent(q)}`);
      setResolvedId(null);
      if (body.matches.length === 1) {
        const m = body.matches[0] as InstrumentMatch;
        setResolvedId(m.id);
        setResolved(`${m.name} · ${m.exchange ?? "n/a"} · currency not in resolve response`);
      } else if (body.matches.length > 1) setResolved(`Choices: ${body.matches.map((m) => `${m.name} (${m.exchange ?? "n/a"})`).join(", ")}`);
      else setResolved("No match");
    } catch (e) {
      setResolved(e instanceof ApiError ? `Lookup failed: ${e.message}` : "Lookup unavailable");
    }
  };

  const book = async () => {
    if (inFlight.current || readOnly) return;
    const errs = clientErrors({ ...form, fx_usd: fxValue });
    setErrors(errs);
    if (Object.keys(errs).length > 0) {
      setMessage(errs.price ?? "");
      document.querySelector<HTMLElement>('[data-field="4"]')?.focus();
      return;
    }
    inFlight.current = true;
    setBooking(true);
    try {
      if (resolvedId === null) {
        setMessage("Resolve the instrument first (one match)");
        return;
      }
      const body = {
        account: form.account_id,
        instrument_id: resolvedId,
        side: form.side === "BUY" ? "buy" : "sell",
        quantity: form.qty,
        price: form.price,
        fees: form.fees,
        currency: form.currency,
        trade_date: form.trade_date,
        fx_to_usd: fxValue === "" ? null : fxValue,
      };
      const res = await apiFetch("/api/trades", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      if (res.ok) {
        const out = (await res.json()) as { id: string };
        setMessage(`Trade ${out.id} booked`);
        setErrors({});
        setForm((f) => ({ ...emptyForm(today), account_id: f.account_id, side: f.side }));
        await Promise.all(["pf", "trades", "portfolio-summary"].map((k) => queryClient.invalidateQueries({ queryKey: [k] })));
      } else {
        const body = await res.json().catch(() => null);
        const fe = serverErrors(body);
        setErrors(fe);
        setMessage(Object.keys(fe).length ? "Trade rejected: fix the fields marked" : `Trade rejected: HTTP ${res.status}`);
        const first = (Object.keys(fe) as (keyof TradeForm)[]).find((k) => FIELD_NUMBER[k] !== undefined);
        if (first) document.querySelector<HTMLElement>(`[data-field="${FIELD_NUMBER[first]}"]`)?.focus();
      }
    } catch (e) {
      setMessage(e instanceof ApiError ? e.message : "Trade not booked: API unreachable");
    } finally {
      inFlight.current = false;
      setBooking(false);
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "8px", padding: "8px" }}>
      <TradeFormView
        form={{ ...form, fx_usd: fxValue }}
        set={set}
        errors={errors}
        booking={booking}
        readOnly={readOnly}
        fxHint={fxHint}
        resolved={resolved}
        message={message}
        onBook={() => void book()}
        onResolve={() => void resolve()}
      />
      <TradesPanel state={queryState(trades)} rows={trades.data?.rows} />
    </div>
  );
}

export default TrdPage;
