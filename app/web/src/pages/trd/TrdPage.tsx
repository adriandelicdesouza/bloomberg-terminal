// TRD: Trades and Orders (docs/spec/frontend/pages/TRD.md). Writes are confirmed, never optimistic.
// Proposed routes (owned by #112 and #102): /api/trades, /api/instruments/resolve, /api/fx/rate, /api/auth/whoami.
// Trades are append-only: the only correction is Reverse (typed Y). No trade edit or delete.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";

import { ApiError, apiFetch, getJson, READ_ONLY_MESSAGE, TOKEN_KEY } from "../../api/client";
import type { Val } from "../../api/val";
import { Banner, DataTable, FormField, Panel, type Column, type MenuItem, type PanelState } from "../../design";
import { money } from "../../format";
import type { Command } from "../../codes/route";
import { cssVar } from "../../theme/tokens";
import { useFieldNumbers, useQueryParam, useRowNumbers } from "../../shell/context";
import { LOCAL_KEY_EVENT } from "../../shell/events";
import type { ResolveMatch, ResolveResponse } from "../../api/schema.gen";
import { asVal, queryState } from "../shared/data";

export interface TradeRow {
  id: string;
  trade_date: string;
  side: "BUY" | "SELL";
  display_name: string;
  /** The security link: present only when the API gives a ticker. */
  ticker?: string;
  instrument_id: string;
  qty: string;
  price: string;
  currency: string;
  fx_usd: Val<string>;
  value_usd: Val<string>;
  fees?: string | null;
  source?: string | null;
  status: string;
  order_id: string | null;
  /** Row number on the current page (11-93), set by the page. */
  rowNo?: number;
}

/**
 * PROPOSED: GET /api/trades is untyped in schema.gen.ts. The item fields are what the route returns today
 * (app/api/routers/trades.py). Market value and order fields are not in that response, so they show unavailable.
 */
export interface TradeItem {
  id: number;
  account: string;
  instrument_id: number;
  ticker?: string | null;
  display_symbol?: string | null;
  name?: string | null;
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

/** Rows per page of the Trades and Orders table (rows 11-93). MORE shows the next page; numbering restarts at 11. */
export const PAGE_SIZE = 83;
export const FIRST_ROW = 11;

function symbolOf(t: TradeItem): string | undefined {
  return t.display_symbol ?? t.ticker ?? undefined;
}

export function toTradeRow(t: TradeItem): TradeRow {
  return {
    id: String(t.id),
    trade_date: t.trade_date,
    side: t.side === "buy" || t.side === "buy_to_cover" ? "BUY" : "SELL",
    // Securities are listed by name; the id is never shown.
    display_name: t.name ?? t.display_symbol ?? t.ticker ?? "Name not stored",
    ...(symbolOf(t) ? { ticker: symbolOf(t) as string } : {}),
    instrument_id: String(t.instrument_id),
    qty: t.quantity,
    price: t.price,
    currency: t.currency ?? "",
    fx_usd: t.fx_to_usd === null ? NOT_IN_ROUTE("no FX rate on this trade") : { status: "ok", value: t.fx_to_usd, source: t.fx_source ?? "", as_of: t.trade_date },
    value_usd: NOT_IN_ROUTE("not in /api/trades"),
    fees: t.fees,
    source: t.fx_source,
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

/** The Show filter: all rows, orders with an order id, or trades without one. */
export type ShowKind = "all" | "orders" | "trades";
export function filterKind(rows: TradeRow[], kind: string): TradeRow[] {
  if (kind === "orders") return rows.filter((r) => r.order_id !== null);
  if (kind === "trades") return rows.filter((r) => r.order_id === null);
  return rows;
}

const tradeColumns: Column<TradeRow>[] = [
  { key: "date", label: "Date", field: (r) => asVal(r.trade_date), format: (s) => s, align: "left", sortable: true, sortAs: "text", command: (r) => (r.rowNo ? String(r.rowNo) : "") },
  { key: "side", label: "Side", field: (r) => asVal(r.side), format: (s) => s, sortable: true, sortAs: "text" },
  { key: "security", label: "Security", field: (r) => asVal(r.display_name), format: (s) => s, sortable: true, sortAs: "text", command: (r) => r.ticker ?? "" },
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

export function TradesPanel({ state, rows, menu = [], footer }: { state: PanelState; rows?: TradeRow[]; menu?: MenuItem[]; footer?: React.ReactNode }) {
  const [sort, setSort] = useState<{ key: string; dir: "asc" | "desc" }>({ key: "date", dir: "desc" });
  return (
    <Panel title="Trades and Orders ▾" state={state} menu={menu}>
      {rows && (
        <DataTable
          caption="Trades and orders"
          columns={tradeColumns}
          rows={rows}
          rowNumberStart={FIRST_ROW}
          sort={sort}
          onSort={setSort}
          emptyMessage="No trades yet · fill the form above and press 7"
        />
      )}
      {footer}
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
  menu?: MenuItem[];
}

/** The New Trade panel: fields 1-7 then the second line (docs/spec/frontend/pages/TRD.md). */
export function TradeFormView(p: TradeFormViewProps) {
  const { form, set, errors } = p;
  const disabled = p.booking || p.readOnly;
  return (
    <Panel title="New Trade ▾" menu={p.menu}>
      <div style={{ display: "flex", flexDirection: "column", gap: "6px", padding: "4px 8px" }}>
        {p.readOnly && <Banner text="Read only: write token needed for changes" kind="problem" />}
        <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", alignItems: "flex-end" }}>
          <FormField n={1} label="Side" name="side" type="select" value={form.side} onChange={(v) => set("side", v as "BUY" | "SELL")} options={[{ value: "BUY", label: "BUY" }, { value: "SELL", label: "SELL" }]} error={errors.side} />
          <FormField n={2} label="Security" name="instrument" type="text" value={form.instrument} onChange={(v) => set("instrument", v)} onBlur={p.onResolve} error={errors.instrument} hint={p.resolved || undefined} />
          <FormField n={3} label="Qty" name="qty" type="decimal" value={form.qty} onChange={(v) => set("qty", v)} error={errors.qty} required />
          <FormField n={4} label="Price" name="price" type="decimal" value={form.price} onChange={(v) => set("price", v)} error={errors.price} required />
          <FormField n={5} label="Take Profit" name="tp" type="decimal" value={form.tp} onChange={(v) => set("tp", v)} error={errors.tp} />
          <FormField n={6} label="Stop Loss" name="sl" type="decimal" value={form.sl} onChange={(v) => set("sl", v)} error={errors.sl} />
          {/* data-submit: typing 7 (or a click) runs Book; the shell focuses other numbered fields instead. */}
          <button type="button" data-field={7} data-cmd="7" data-submit="" disabled={disabled} aria-disabled={disabled || undefined} onClick={p.onBook}>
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

/** The row popover (TRD.md): trade id, fees, source, created-at, Reverse (typed Y) and Edit TP/SL. */
export function TradeDetailPanel(p: {
  row: TradeRow;
  readOnly: boolean;
  reversing: boolean;
  reverseText: string;
  message: string;
  onReverseText: (v: string) => void;
  onReverse: () => void;
  onClose: () => void;
}) {
  const reverseOk = !p.readOnly && !p.reversing && p.reverseText === "Y";
  const orderReason = "No order on this trade: TP and SL are set with the order";
  return (
    <Panel title={`Trade ${p.row.id} ▾`} menu={[{ label: "Close", onSelect: p.onClose }]}>
      <table style={{ borderCollapse: "collapse", margin: "4px 8px" }}>
        <tbody>
          <tr>
            <th scope="row" style={{ textAlign: "left", fontWeight: 400, color: cssVar("text.label"), padding: "1px 8px" }}>Trade id</th>
            <td style={{ padding: "1px 8px" }}>{p.row.id}</td>
          </tr>
          <tr>
            <th scope="row" style={{ textAlign: "left", fontWeight: 400, color: cssVar("text.label"), padding: "1px 8px" }}>Fees</th>
            <td style={{ padding: "1px 8px" }}>{p.row.fees ?? "n/a (not in /api/trades)"}</td>
          </tr>
          <tr>
            <th scope="row" style={{ textAlign: "left", fontWeight: 400, color: cssVar("text.label"), padding: "1px 8px" }}>Source</th>
            <td style={{ padding: "1px 8px" }}>{p.row.source ?? "n/a"}</td>
          </tr>
          <tr>
            <th scope="row" style={{ textAlign: "left", fontWeight: 400, color: cssVar("text.label"), padding: "1px 8px" }}>Created</th>
            <td style={{ padding: "1px 8px" }}>n/a (not in /api/trades)</td>
          </tr>
        </tbody>
      </table>
      <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", alignItems: "center", padding: "4px 8px" }}>
        <label>
          Type Y to reverse trade {p.row.id}{" "}
          <input
            aria-label="Type Y to confirm the reversal"
            value={p.reverseText}
            disabled={p.readOnly}
            onChange={(e) => p.onReverseText(e.target.value)}
            style={{ background: cssVar("bg.input"), color: cssVar("text.value"), border: 0, font: "inherit", width: "3ch" }}
          />
        </label>{" "}
        <button type="button" disabled={!reverseOk} aria-disabled={!reverseOk || undefined} onClick={p.onReverse}>
          {p.reversing ? "Reversing…" : "Reverse"}
        </button>{" "}
        <button type="button" disabled title={orderReason} aria-disabled="true">
          Edit TP/SL
        </button>
      </div>
      {p.message && (
        <p role="status" style={{ margin: "0 8px 4px", color: cssVar("text.message") }}>
          {p.message}
        </p>
      )}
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
  const [show, setShow] = useQueryParam("show", "all");
  const [page, setPage] = useState(0);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [reverseText, setReverseText] = useState("");
  const [reversing, setReversing] = useState(false);
  const [detailMessage, setDetailMessage] = useState("");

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

  const kind = filterKind(trades.data?.rows ?? [], show);
  const pageCount = Math.max(1, Math.ceil(kind.length / PAGE_SIZE));
  const currentPage = Math.min(page, pageCount - 1);
  const visible = useMemo(
    () => kind.slice(currentPage * PAGE_SIZE, (currentPage + 1) * PAGE_SIZE).map((r, i) => ({ ...r, rowNo: FIRST_ROW + i })),
    // `kind` is derived from trades.data and show; the memo key is the data identity.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [trades.data, show, currentPage],
  );

  // Typing NN opens that row's popover; the Date cell dispatches the same number.
  const rowMap = useMemo(() => {
    const m: Record<number, Command> = {};
    for (const r of visible) if (r.rowNo !== undefined) m[r.rowNo] = { kind: "local", key: `open:${r.id}` };
    return m;
  }, [visible]);
  useRowNumbers(rowMap);
  useEffect(() => {
    const onLocal = (e: Event) => {
      const key = String((e as CustomEvent<string>).detail);
      if (key.startsWith("open:")) {
        setSelectedId(key.slice(5));
        setReverseText("");
        setDetailMessage("");
      }
    };
    window.addEventListener(LOCAL_KEY_EVENT, onLocal);
    return () => window.removeEventListener(LOCAL_KEY_EVENT, onLocal);
  }, []);
  const selected = selectedId === null ? undefined : (trades.data?.rows ?? []).find((r) => r.id === selectedId);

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
        setResolved([m.name, m.exchange, m.currency].filter((part) => part).join(" · "));
      } else if (body.matches.length > 1) setResolved(`Choices: ${body.matches.map((m) => `${m.name} (${m.exchange ?? "n/a"})`).join(", ")}`);
      else setResolved("No match");
    } catch (e) {
      setResolved(e instanceof ApiError ? `Lookup failed: ${e.message}` : "Lookup unavailable");
    }
  };

  const invalidateTrades = () => Promise.all(["pf", "trades", "portfolio-summary"].map((k) => queryClient.invalidateQueries({ queryKey: [k] })));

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
        await invalidateTrades();
      } else if (res.status === 401) {
        setMessage(READ_ONLY_MESSAGE);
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

  // Reverse is the only correction (a new append-only entry). Needs the typed Y.
  const reverse = async (row: TradeRow) => {
    if (reversing || readOnly || reverseText !== "Y") return;
    setReversing(true);
    try {
      const res = await apiFetch(`/api/trades/${encodeURIComponent(row.id)}/reverse`, { method: "POST" });
      if (res.ok) {
        setDetailMessage(`Trade ${row.id} reversed`);
        setReverseText("");
        await invalidateTrades();
      } else if (res.status === 401) setDetailMessage(READ_ONLY_MESSAGE);
      else setDetailMessage(`Reverse rejected: HTTP ${res.status}`);
    } catch (e) {
      setDetailMessage(e instanceof ApiError ? e.message : "Reverse not done: API unreachable");
    } finally {
      setReversing(false);
    }
  };

  const showMenu: MenuItem[] = [
    { label: "Show all", onSelect: () => { setShow("all"); setPage(0); } },
    { label: "Show open orders", onSelect: () => { setShow("orders"); setPage(0); } },
    { label: "Show trades only", onSelect: () => { setShow("trades"); setPage(0); } },
  ];
  const clearMenu: MenuItem[] = [
    {
      label: "Clear form",
      onSelect: () => {
        setForm(emptyForm(today));
        setErrors({});
        setMessage("");
      },
    },
  ];
  const remaining = kind.length - (currentPage + 1) * PAGE_SIZE;
  const footer =
    kind.length > PAGE_SIZE ? (
      <div style={{ padding: "2px 8px", display: "flex", gap: "12px", color: cssVar("text.muted") }}>
        <span>
          Page {currentPage + 1} of {pageCount} · {kind.length} rows
        </span>
        {remaining > 0 ? (
          <button type="button" onClick={() => setPage(currentPage + 1)} style={{ background: "none", border: 0, font: "inherit", color: cssVar("text.label"), cursor: "pointer", padding: 0 }}>
            MORE
          </button>
        ) : null}
      </div>
    ) : null;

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
        menu={clearMenu}
      />
      <TradesPanel state={queryState(trades)} rows={trades.data ? visible : undefined} menu={showMenu} footer={footer} />
      {selected && (
        <TradeDetailPanel
          row={selected}
          readOnly={readOnly}
          reversing={reversing}
          reverseText={reverseText}
          message={detailMessage}
          onReverseText={setReverseText}
          onReverse={() => void reverse(selected)}
          onClose={() => setSelectedId(null)}
        />
      )}
    </div>
  );
}

export default TrdPage;
