// TRD: Trades and Orders (docs/spec/frontend/pages/TRD.md). Writes are confirmed, never optimistic.
// Proposed routes (owned by #112 and #102): /api/trades, /api/instruments/resolve, /api/fx/rate, /api/auth/whoami.
// Trades are append-only: the only correction is Reverse (typed Y). No trade edit or delete.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";

import { ApiError, apiFetch, getJson, READ_ONLY_MESSAGE, TOKEN_KEY } from "../../api/client";
import type { Val } from "../../api/val";
import { Banner, DataTable, FormField, Panel, type Column, type MenuItem, type PanelState } from "../../design";
import { compareDecimal, money, price, qty } from "../../format";
import type { Command } from "../../codes/route";
import { cssVar } from "../../theme/tokens";
import { useFieldNumbers, useQueryParam, useRowNumbers, useShellApi } from "../../shell/context";
import { LOCAL_KEY_EVENT } from "../../shell/events";
import type { Quote as QuoteValue, ResolveMatch, ResolveResponse } from "../../api/schema.gen";
import { asVal, queryState } from "../shared/data";
import { type PickedSecurity, SecurityPicker } from "./SecurityPicker";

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
  value_usd?: string | null;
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
    // Securities are listed by ticker, as PORT does; the name is only a fallback.
    display_name: t.display_symbol ?? t.ticker ?? t.name ?? "Name not stored",
    ...(symbolOf(t) ? { ticker: symbolOf(t) as string } : {}),
    instrument_id: String(t.instrument_id),
    qty: t.quantity,
    price: t.price,
    currency: t.currency ?? "",
    fx_usd: t.fx_to_usd === null ? NOT_IN_ROUTE("no FX rate on this trade") : { status: "ok", value: t.fx_to_usd, source: t.fx_source ?? "", as_of: t.trade_date },
    value_usd: t.value_usd == null ? NOT_IN_ROUTE("no FX rate on this trade") : { status: "ok", value: t.value_usd, source: t.fx_source ?? "", as_of: t.trade_date },
    fees: t.fees,
    source: t.fx_source,
    status: "booked",
    order_id: null,
  };
}

type InstrumentMatch = ResolveMatch;

interface ContractValue {
  underlying: string | null;
  right: string;
  strike: string;
  expiry: string;
  style: string;
  multiplier: number;
}
type ContractResponse = { status: "ok"; value: ContractValue } | { status: "unavailable"; reason: string };

export interface TradeForm {
  /** Blank until the person picks BUY or SELL; a blank side is never booked. */
  side: "BUY" | "SELL" | "";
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
  /** Option contract fields (shown when the security is an option). Names match the API's OptionIn. */
  underlying: string;
  right: "CALL" | "PUT";
  strike: string;
  expiry: string;
  style: "American" | "European";
  fee_per_contract: string;
}

/** Fee per contract when the form does not say otherwise (TRD.md, Options). */
export const DEFAULT_FEE_PER_CONTRACT = "0.65";

export type FieldErrors = Partial<Record<keyof TradeForm, string>>;

/** The form's numbered fields (the Book button is 7). */
const FIELD_NUMBER: Partial<Record<keyof TradeForm, number>> = { side: 1, instrument: 2, qty: 3, price: 4, tp: 5, sl: 6 };

export function torontoToday(now: Date = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "America/Toronto", year: "numeric", month: "2-digit", day: "2-digit" }).format(now);
}

/** The account the form books to until the user types another (the book's MAIN account). */
export const DEFAULT_ACCOUNT = "MAIN";

export interface PreviewPosition {
  quantity: string;
  direction: "long" | "short" | null;
  cost_basis_usd?: string;
  avg_cost_usd?: string;
}
/** POST /api/trades/preview: computed by the API from the ledger. The browser only formats it. */
export interface TradePreview {
  status: "ok";
  account: string;
  position_before: PreviewPosition;
  position_after: PreviewPosition;
  cash_before: Record<string, string>;
  cash_after: Record<string, string>;
  cash_delta: Record<string, string>;
  fx_source: string | null;
}

/** The booking body for POST /api/trades and POST /api/trades/preview (the same TradeIn). */
/** The TradeIn body sent to POST /api/trades and /api/trades/preview. */
export interface BookingBody {
  account: string;
  instrument_id: number;
  side: string;
  quantity: string;
  price: string;
  fees?: string;
  currency: string;
  trade_date: string;
  fx_usd: string | null;
  option?: {
    underlying: string;
    right: string;
    strike: string;
    expiry: string;
    style: string;
    multiplier: number;
    fee_per_contract: string;
  };
}

export function bookingBody(form: TradeForm, instrumentId: number, fxValue: string, isOption = false): BookingBody {
  const base: BookingBody = {
    account: form.account_id.trim() || DEFAULT_ACCOUNT,
    instrument_id: instrumentId,
    side: form.side === "BUY" ? "buy" : "sell",
    quantity: form.qty.trim(),
    price: form.price.trim(),
    fees: form.fees.trim() === "" ? "0" : form.fees.trim(),
    currency: form.currency.trim().toUpperCase(),
    trade_date: form.trade_date,
    fx_usd: fxValue.trim() === "" ? null : fxValue.trim(),
  };
  if (!isOption) return base;
  // An option's fee is fee_per_contract x contracts, computed by the server, so no fees field is sent.
  const rest = { ...base, fees: undefined };
  return {
    ...rest,
    option: {
      underlying: form.underlying.trim().toUpperCase(),
      right: form.right === "CALL" ? "call" : "put",
      strike: form.strike.trim(),
      expiry: form.expiry,
      style: form.style,
      multiplier: 100,
      fee_per_contract: form.fee_per_contract.trim() === "" ? DEFAULT_FEE_PER_CONTRACT : form.fee_per_contract.trim(),
    },
  };
}

/**
 * Currencies whose post-trade cash is below zero (overdraft or unintended margin borrowing).
 * Sign check only, via compareDecimal; the amounts are shown as the API sent them.
 */
export function negativeCashCurrencies(p: TradePreview): string[] {
  return Object.entries(p.cash_after)
    .filter(([, v]) => compareDecimal(v, "0") < 0)
    .map(([ccy, v]) => `${ccy} ${money(v, 2)}`);
}

/** Warning line for negative post-trade cash, or undefined when every currency stays at or above zero. */
export function negativeCashWarning(p: TradePreview): string | undefined {
  const neg = negativeCashCurrencies(p);
  return neg.length ? `Warning: post-trade cash is negative (${neg.join(" · ")}). Booking would borrow or overdraw.` : undefined;
}

/** One line for the preview: position before and after, cost basis and cash change. Formats only. */
export function previewText(p: TradePreview): string {
  const qty = (x: PreviewPosition) => money(x.quantity, 2);
  const after = p.position_after;
  const cost = after.cost_basis_usd !== undefined ? `cost basis USD ${money(after.cost_basis_usd, 2)}` : "no position";
  const cash = Object.entries(p.cash_delta)
    .map(([ccy, v]) => `cash ${ccy} ${money(v, 2)}`)
    .join(" · ");
  return `Position ${qty(p.position_before)} → ${qty(after)} · ${cost}${cash ? ` · ${cash}` : ""}`;
}

export function emptyForm(today: string): TradeForm {
  return {
    side: "",
    instrument: "",
    qty: "",
    price: "",
    tp: "",
    sl: "",
    account_id: "",
    trade_date: today,
    currency: "USD",
    fx_usd: "",
    fees: "0",
    underlying: "",
    right: "CALL",
    strike: "",
    expiry: "",
    style: "American",
    fee_per_contract: DEFAULT_FEE_PER_CONTRACT,
  };
}

/** Prefill TradeForm from URL query parameters (?instrument=...&side=BUY|SELL&qty=...&price=...). */
export function initialFormFromQuery(query: string, today: string): TradeForm {
  const base = emptyForm(today);
  const params = new URLSearchParams(query);
  const side = params.get("side")?.trim().toUpperCase();
  if (side === "BUY" || side === "SELL") base.side = side;
  const instrument = params.get("instrument")?.trim();
  if (instrument) base.instrument = instrument;
  const price = params.get("price")?.trim();
  if (price) base.price = price;
  const qtyParam = params.get("qty")?.trim();
  if (qtyParam) base.qty = qtyParam;
  return base;
}

/**
 * Oversell guardrail for SELL: a quantity above the held long would flip the position short.
 * This is a display and booking guard only; the ledger stays the authority on positions.
 */
export function oversellMessage(qtyText: string, heldQty: string | null | undefined): string | undefined {
  const q = qtyText.trim();
  const held = heldQty?.replace(/,/g, "") ?? "";
  if (!/^\d+(\.\d+)?$/.test(q) || !/^\d+(\.\d+)?$/.test(held)) return undefined;
  return compareDecimal(q, held) > 0 ? `Exceeds held quantity ${heldQty}: a sell above it would open a short` : undefined;
}

/** Client checks only the required price (no back-dated fill). Everything else is validated by the server. */
export function clientErrors(f: TradeForm, heldQty?: string | null): FieldErrors {
  const e: FieldErrors = {};
  if (f.side === "") e.side = "Choose BUY or SELL";
  if (f.price.trim() === "") e.price = "Price is required: enter the fill price";
  if (f.side === "SELL") {
    const over = oversellMessage(f.qty, heldQty);
    if (over) e.qty = over;
  }
  return e;
}

/** The API's error codes (app/api/routers/trades.py) that name a form field. */
const CODE_FIELD: Record<string, keyof TradeForm> = {
  fx_required: "fx_usd",
  bad_fx: "fx_usd",
  unsupported_kind: "instrument",
  bad_amount: "qty",
  bad_dates: "trade_date",
  not_an_option: "instrument",
  unknown_contract: "underlying",
  missing_contract: "underlying",
  bad_contracts: "qty",
};

/** Map a 422 body to field errors: {detail: {fields}} or {detail: {code, detail}}. */
export function serverErrors(body: unknown): FieldErrors {
  const d = (body as { detail?: { fields?: Record<string, string>; code?: string; detail?: string } } | null)?.detail;
  const out: FieldErrors = {};
  for (const [k, v] of Object.entries(d?.fields ?? {})) out[k as keyof TradeForm] = v;
  const field = d?.code ? CODE_FIELD[d.code] : undefined;
  if (field && d?.detail) out[field] = d.detail;
  return out;
}

/** The API's plain message for a rejected booking, or undefined. */
export function errorDetail(body: unknown): string | undefined {
  const d = (body as { detail?: { detail?: unknown } } | null)?.detail?.detail;
  return typeof d === "string" ? d : undefined;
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
  { key: "qty", label: "Qty", field: (r) => asVal(r.qty), format: qty },
  { key: "price", label: "Price", field: (r) => asVal(r.price), format: price },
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

interface FxPairResponse {
  status: "ok" | "unavailable";
  value?: {
    base_currency: string;
    quote_currency: string;
    pair: string;
    spot_rate: string | null;
    rate_date: string | null;
    source: string;
  };
}

interface BondDetailsResponse {
  status: "ok" | "unavailable";
  value?: {
    issuer: string;
    coupon_rate: string;
    coupon_frequency: number;
    day_count: string;
    issue_date: string;
    maturity_date: string;
    face: string;
    currency: string;
    callable: boolean;
    valuation?: {
      status: string;
      value?: {
        clean: string;
        dirty: string;
        accrued: string;
        ytm: string;
        modified_duration: string;
      };
    };
  };
}

interface BondInfo {
  issuer: string;
  coupon_rate: string;
  maturity_date: string;
  clean: string | null;
  dirty: string | null;
  accrued: string | null;
  ytm: string | null;
}

export interface TradeFormViewProps {
  form: TradeForm;
  set: <K extends keyof TradeForm>(k: K, v: TradeForm[K]) => void;
  errors: FieldErrors;
  booking: boolean;
  readOnly: boolean;
  fxHint: string;
  resolved: string;
  /** Market price hint for the Price field (source and time), set when a security is picked. */
  marketHint?: string;
  message: string;
  /** The API's preview line (previewText), or undefined before there is one. */
  preview?: string;
  previewError?: string;
  /** Set when the preview leaves any currency's cash below zero (negativeCashWarning). */
  cashWarning?: string;
  onBook: () => void;
  onResolve: () => void;
  /** Opens the security picker (the magnifier beside Security). Omit to hide it. */
  onOpenPicker?: () => void;
  /** Held long quantity for a SELL (shown beside Qty, filled by Max). Null hides both. */
  heldQty?: string | null;
  onMax?: () => void;
  menu?: MenuItem[];
  /** True when the resolved security is an option: shows the contract fields. */
  isOption?: boolean;
  /** Populated when the resolved security is an FX pair. */
  fxPairInfo?: { pair: string; spot_rate: string | null; rate_date: string | null } | null;
  /** Populated when the resolved security is a bond. */
  bondInfo?: BondInfo | null;
  /** Populated when the resolved security is a cash currency holding. */
  cashInfo?: { currency: string } | null;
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
          <FormField n={1} label="Side" name="side" type="select" value={form.side} onChange={(v) => set("side", v as "BUY" | "SELL")} options={[{ value: "", label: "Choose BUY or SELL" }, { value: "BUY", label: "BUY" }, { value: "SELL", label: "SELL" }]} error={errors.side} />
          <FormField n={2} label="Security" name="instrument" type="text" value={form.instrument} onChange={(v) => set("instrument", v)} onBlur={p.onResolve} error={errors.instrument} hint={p.resolved || undefined} />
          {p.onOpenPicker && (
            <button type="button" aria-label="Search securities" title="Search securities" onClick={p.onOpenPicker} style={{ alignSelf: "flex-end" }}>
              🔍
            </button>
          )}
          <FormField n={3} label="Qty" name="qty" type="decimal" value={form.qty} onChange={(v) => set("qty", v)} error={errors.qty ?? oversellMessage(form.qty, p.heldQty)} required hint={p.heldQty ? `held ${p.heldQty}` : undefined} />
          {p.heldQty != null && (
            <button type="button" aria-label="Max quantity" title={`Fill the held quantity (${p.heldQty})`} disabled={disabled} onClick={p.onMax}>
              Max
            </button>
          )}
          <FormField n={4} label="Price" name="price" type="decimal" value={form.price} onChange={(v) => set("price", v)} error={errors.price} required hint={p.marketHint || undefined} />
          <FormField n={5} label="Take Profit" name="tp" type="decimal" value={form.tp} onChange={(v) => set("tp", v)} error={errors.tp} />
          <FormField n={6} label="Stop Loss" name="sl" type="decimal" value={form.sl} onChange={(v) => set("sl", v)} error={errors.sl} />
          {/* data-submit: typing 7 (or a click) runs Book; the shell focuses other numbered fields instead. */}
          <button type="button" data-field={7} data-cmd="7" data-submit="" disabled={disabled} aria-disabled={disabled || undefined} onClick={p.onBook}>
            {p.booking ? "Booking…" : "7) Book"}
          </button>
        </div>
        {p.isOption && (
          <div aria-label="Option contract" style={{ display: "flex", gap: "8px", flexWrap: "wrap", alignItems: "flex-end" }}>
            <FormField n={0} label="Underlying" name="underlying" type="text" value={form.underlying} onChange={(v) => set("underlying", v)} error={errors.underlying} required />
            <FormField n={0} label="Right" name="right" type="select" value={form.right} onChange={(v) => set("right", v as "CALL" | "PUT")} options={[{ value: "CALL", label: "Call" }, { value: "PUT", label: "Put" }]} error={errors.right} />
            <FormField n={0} label="Strike" name="strike" type="decimal" value={form.strike} onChange={(v) => set("strike", v)} error={errors.strike} required />
            <FormField n={0} label="Expiry" name="expiry" type="date" value={form.expiry} onChange={(v) => set("expiry", v)} error={errors.expiry} required />
            <FormField n={0} label="Style" name="style" type="select" value={form.style} onChange={(v) => set("style", v as "American" | "European")} options={[{ value: "American", label: "American (equity)" }, { value: "European", label: "European (index)" }]} error={errors.style} />
            <FormField n={0} label="Fee per contract" name="fee_per_contract" type="decimal" value={form.fee_per_contract} onChange={(v) => set("fee_per_contract", v)} error={errors.fee_per_contract} />
          </div>
        )}
        {p.fxPairInfo && (
          <div aria-label="FX pair" style={{ display: "flex", gap: "12px", fontSize: "12px", color: cssVar("text.secondary") }}>
            <span>
              <strong style={{ color: cssVar("text.label") }}>Pair</strong> {p.fxPairInfo.pair}
            </span>
            <span>
              <strong style={{ color: cssVar("text.label") }}>Spot</strong> {p.fxPairInfo.spot_rate ?? "n/a"}
              {p.fxPairInfo.rate_date ? ` (${p.fxPairInfo.rate_date})` : ""}
            </span>
          </div>
        )}
        {p.bondInfo && (
          <div aria-label="Bond terms" style={{ display: "flex", gap: "12px", flexWrap: "wrap", fontSize: "12px", color: cssVar("text.secondary") }}>
            <span>
              <strong style={{ color: cssVar("text.label") }}>Issuer</strong> {p.bondInfo.issuer}
            </span>
            <span>
              <strong style={{ color: cssVar("text.label") }}>Coupon</strong> {p.bondInfo.coupon_rate}
            </span>
            <span>
              <strong style={{ color: cssVar("text.label") }}>Mat</strong> {p.bondInfo.maturity_date}
            </span>
            <span>
              <strong style={{ color: cssVar("text.label") }}>Clean</strong> {p.bondInfo.clean ?? "n/a"}
            </span>
            <span>
              <strong style={{ color: cssVar("text.label") }}>Accrued</strong> {p.bondInfo.accrued ?? "n/a"}
            </span>
            <span>
              <strong style={{ color: cssVar("text.label") }}>Dirty</strong> {p.bondInfo.dirty ?? "n/a"}
            </span>
            <span>
              <strong style={{ color: cssVar("text.label") }}>YTM</strong> {p.bondInfo.ytm ?? "n/a"}
            </span>
          </div>
        )}
        {p.cashInfo && (
          <div aria-label="Cash holding" style={{ display: "flex", gap: "12px", fontSize: "12px", color: cssVar("text.secondary") }}>
            <span>
              <strong style={{ color: cssVar("text.label") }}>Cash Currency</strong> {p.cashInfo.currency}
            </span>
            <span>
              <strong style={{ color: cssVar("text.label") }}>Unit</strong> 1.0000 {p.cashInfo.currency}
            </span>
          </div>
        )}
        <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", alignItems: "flex-end", color: cssVar("text.label") }}>
          <FormField n={0} label="Account" name="account_id" type="text" value={form.account_id} onChange={(v) => set("account_id", v)} error={errors.account_id} />
          <FormField n={0} label="Trade date" name="trade_date" type="date" value={form.trade_date} onChange={(v) => set("trade_date", v)} error={errors.trade_date} />
          <FormField n={0} label="Ccy" name="currency" type="text" value={form.currency} onChange={(v) => set("currency", v)} error={errors.currency} />
          <FormField n={0} label="FX to USD" name="fx_usd" type="decimal" value={form.fx_usd} onChange={(v) => set("fx_usd", v)} error={errors.fx_usd} hint={p.fxHint || undefined} />
          <FormField n={0} label="Fees" name="fees" type="decimal" value={form.fees} onChange={(v) => set("fees", v)} error={errors.fees} />
        </div>
        {(p.preview || p.previewError) && (
          <p aria-label="Portfolio preview" style={{ margin: 0, color: cssVar(p.previewError ? "text.muted" : "text.value") }}>
            {p.preview ?? `Preview unavailable: ${p.previewError}`}
          </p>
        )}
        {p.cashWarning && (
          <p role="alert" aria-label="Negative cash warning" style={{ margin: 0, color: cssVar("text.message") }}>
            {p.cashWarning}
          </p>
        )}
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

/** Read-only call (no write token): POST the booking body to the preview route and return the API's numbers. */
async function postPreview(bodyJson: string): Promise<TradePreview> {
  const res = await fetch("/api/trades/preview", { method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json" }, body: bodyJson });
  const body = (await res.json().catch(() => null)) as TradePreview | { detail?: { detail?: string } } | null;
  if (!res.ok) throw new Error(errorDetail(body) ?? `HTTP ${res.status}`);
  return body as TradePreview;
}

/** The value after `ms` of no change: the preview waits for the user to pause typing. */
export function useDebounced<T>(value: T, ms: number): T {
  const [shown, setShown] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setShown(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return shown;
}

export function TrdPage() {
  const queryClient = useQueryClient();
  const { route } = useShellApi();
  const trdQuery = route.kind === "global" && route.code === "TRD" ? route.query : "";
  const today = torontoToday();
  const [form, setForm] = useState<TradeForm>(() => initialFormFromQuery(trdQuery, today));
  const [errors, setErrors] = useState<FieldErrors>({});
  const [booking, setBooking] = useState(false);
  const inFlight = useRef(false);
  const [message, setMessage] = useState("");
  const [resolved, setResolved] = useState("");
  const [resolvedId, setResolvedId] = useState<number | null>(null);
  const [resolvedKind, setResolvedKind] = useState("");
  const [fxPairInfo, setFxPairInfo] = useState<{ pair: string; spot_rate: string | null; rate_date: string | null } | null>(null);
  const [bondInfo, setBondInfo] = useState<BondInfo | null>(null);
  const [cashInfo, setCashInfo] = useState<{ currency: string } | null>(null);
  const [pickerOpen, setPickerOpen] = useState(false);
  /** Open long quantity in the chosen account, from the picker (SELL only). Null when unknown. */
  const [heldQty, setHeldQty] = useState<string | null>(null);
  const pickSeq = useRef(0);
  const [marketHint, setMarketHint] = useState("");
  /** Autofill Price from the stored market quote. Only fills an empty price, so a typed price wins. */
  const fillMarket = async (id: number) => {
    setMarketHint("market: looking up…");
    try {
      const q = await queryClient.fetchQuery({
        queryKey: ["trade-quote", id],
        queryFn: () => getJson<Val<QuoteValue>>(`/api/instruments/${id}/quote`),
        staleTime: 60_000,
      });
      if (q.status === "ok" && q.value.last) {
        setForm((f) => (f.price.trim() === "" ? { ...f, price: q.value.last ?? "" } : f));
        setMarketHint(`market ${q.value.last} · ${q.source} ${q.as_of}`);
      } else {
        setMarketHint(`no market price: ${q.status === "ok" ? "no last price" : q.reason}`);
      }
    } catch {
      setMarketHint("market price unavailable");
    }
  };
  /** Fill the option fields from the stored contract, so they match what booking checks. */
  const fillContract = async (id: number) => {
    try {
      const c = await queryClient.fetchQuery({
        queryKey: ["option-contract", id],
        queryFn: () => getJson<ContractResponse>(`/api/instruments/${id}/contract`),
        staleTime: 300_000,
      });
      if (c.status === "ok") {
        setForm((f) => ({
          ...f,
          underlying: c.value.underlying ?? "",
          right: c.value.right === "PUT" ? "PUT" : "CALL",
          strike: c.value.strike,
          expiry: c.value.expiry,
          style: c.value.style === "European" ? "European" : "American",
        }));
      }
    } catch {
      // No contract to fill: the option fields stay as typed, and booking still checks them.
    }
  };
  const fillFxPair = async (id: number) => {
    try {
      const fx = await queryClient.fetchQuery({
        queryKey: ["fx-pair", id],
        queryFn: () => getJson<FxPairResponse>(`/api/instruments/${id}/fx-pair`),
        staleTime: 300_000,
      });
      if (fx.status === "ok" && fx.value) {
        const { pair, spot_rate, rate_date, quote_currency } = fx.value;
        setFxPairInfo({ pair, spot_rate, rate_date });
        setForm((f) => ({
          ...f,
          currency: quote_currency || f.currency,
          price: f.price === "" && spot_rate ? spot_rate : f.price,
        }));
      }
    } catch {
      setFxPairInfo(null);
    }
  };
  const fillBond = async (id: number) => {
    try {
      const b = await queryClient.fetchQuery({
        queryKey: ["bond-details", id],
        queryFn: () => getJson<BondDetailsResponse>(`/api/instruments/${id}/bond`),
        staleTime: 300_000,
      });
      if (b.status === "ok" && b.value) {
        const val = b.value.valuation?.status === "ok" ? b.value.valuation.value : undefined;
        setBondInfo({
          issuer: b.value.issuer,
          coupon_rate: b.value.coupon_rate,
          maturity_date: b.value.maturity_date,
          clean: val?.clean ?? null,
          dirty: val?.dirty ?? null,
          accrued: val?.accrued ?? null,
          ytm: val?.ytm ?? null,
        });
        setForm((f) => ({
          ...f,
          currency: b.value?.currency || f.currency,
          price: f.price === "" && val?.clean ? val.clean : f.price,
        }));
      }
    } catch {
      setBondInfo(null);
    }
  };
  const fillCash = (ccy: string) => {
    const code = ccy.trim().toUpperCase() || "USD";
    setCashInfo({ currency: code });
    setForm((f) => ({
      ...f,
      currency: code,
      price: f.price === "" ? "1.0000" : f.price,
    }));
  };
  const pick = (s: PickedSecurity) => {
    pickSeq.current += 1;
    set("instrument", s.ticker);
    setResolvedId(s.id);
    setResolvedKind(s.kind);
    setFxPairInfo(null);
    setBondInfo(null);
    setCashInfo(null);
    setHeldQty(s.held_qty ?? null);
    setResolved([s.name, s.currency, s.held_qty ? `held ${s.held_qty}` : ""].filter((part) => part).join(" · "));
    setPickerOpen(false);
    void fillMarket(s.id);
    if (s.kind === "option") void fillContract(s.id);
    if (s.kind === "fx_pair") void fillFxPair(s.id);
    if (s.kind === "bond") void fillBond(s.id);
    if (s.kind === "cash") {
      fillCash(s.currency || s.ticker);
      void fillFxPair(s.id);
    }
  };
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

  // The preview is computed by POST /api/trades/preview (writes nothing), for the resolved instrument once qty and price are in.
  const previewKey = resolvedId !== null && form.qty.trim() !== "" && form.price.trim() !== "" ? JSON.stringify(bookingBody(form, resolvedId, fxValue, resolvedKind === "option")) : "";
  const debouncedKey = useDebounced(previewKey, 300);
  const preview = useQuery({
    queryKey: ["trades", "preview", debouncedKey],
    queryFn: () => postPreview(debouncedKey),
    enabled: debouncedKey !== "",
    retry: false,
  });
  // Show only a preview for the form as it is now, never one left over from an earlier entry.
  const previewCurrent = previewKey !== "" && debouncedKey === previewKey;

  useFieldNumbers([1, 2, 3, 4, 5, 6, 7]);

  const set = <K extends keyof TradeForm>(k: K, v: TradeForm[K]) => setForm((f) => ({ ...f, [k]: v }));

  const resolve = async (overrideInstrument?: string) => {
    const q = (overrideInstrument ?? form.instrument).trim();
    setHeldQty(null);
    if (!q) return setResolved("");
    const seq = pickSeq.current;
    try {
      const body = await getJson<ResolveResponse>(`/api/instruments/resolve?q=${encodeURIComponent(q)}`);
      if (seq !== pickSeq.current) return; // a pick made while this lookup ran wins
      setResolvedId(null);
      setResolvedKind("");
      setFxPairInfo(null);
      setBondInfo(null);
      setCashInfo(null);
      if (body.matches.length === 1) {
        const m = body.matches[0] as InstrumentMatch;
        setResolvedId(m.id);
        setResolvedKind(m.kind);
        void fillMarket(m.id);
        if (m.kind === "option") void fillContract(m.id);
        if (m.kind === "fx_pair") void fillFxPair(m.id);
        if (m.kind === "bond") void fillBond(m.id);
        if (m.kind === "cash") {
          fillCash(m.currency || m.ticker);
          void fillFxPair(m.id);
        }
        setResolved([m.name, m.exchange, m.currency].filter((part) => part).join(" · "));
      } else if (body.matches.length > 1) setResolved(`Choices: ${body.matches.map((m) => `${m.name} (${m.exchange ?? "n/a"})`).join(", ")}`);
      else setResolved("No match");
    } catch (e) {
      setResolved(e instanceof ApiError ? `Lookup failed: ${e.message}` : "Lookup unavailable");
    }
  };

  const lastPrefillRef = useRef("");
  useEffect(() => {
    if (route.kind !== "global" || route.code !== "TRD") return;
    const params = new URLSearchParams(route.query);
    const inst = params.get("instrument")?.trim() ?? "";
    if (!inst) return;
    const side = params.get("side")?.trim().toUpperCase();
    const px = params.get("price")?.trim() ?? "";
    const key = `${inst}|${side ?? ""}|${px}`;
    if (lastPrefillRef.current === key) return;
    lastPrefillRef.current = key;
    setForm((f) => ({
      ...f,
      instrument: inst,
      ...(side === "BUY" || side === "SELL" ? { side } : {}),
      ...(px ? { price: px } : {}),
    }));
    void resolve(inst);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- re-run only when TRD query prefill fields change
  }, [route.kind, route.kind === "global" ? route.code : "", route.query]);

  const invalidateTrades = () => Promise.all(["pf", "trades", "portfolio-summary"].map((k) => queryClient.invalidateQueries({ queryKey: [k] })));

  const book = async () => {
    if (inFlight.current || readOnly) return;
    const errs = clientErrors({ ...form, fx_usd: fxValue }, form.side === "SELL" ? heldQty : null);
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
      const body = bookingBody(form, resolvedId, fxValue, resolvedKind === "option");
      const res = await apiFetch("/api/trades", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      if (res.ok) {
        const out = (await res.json()) as { item: { id: number } };
        setMessage(`Trade ${out.item.id} booked`);
        setErrors({});
        // The form stays open: the account, side and contract carry over to the next entry.
        setForm((f) => ({
          ...emptyForm(today),
          account_id: f.account_id,
          side: f.side,
          underlying: f.underlying,
          right: f.right,
          strike: f.strike,
          expiry: f.expiry,
          style: f.style,
          fee_per_contract: f.fee_per_contract,
        }));
        await invalidateTrades();
      } else if (res.status === 401) {
        setMessage(READ_ONLY_MESSAGE);
      } else {
        const body = await res.json().catch(() => null);
        const fe = serverErrors(body);
        setErrors(fe);
        const detail = errorDetail(body);
        setMessage(detail ? `Trade rejected: ${detail}` : Object.keys(fe).length ? "Trade rejected: fix the fields marked" : `Trade rejected: HTTP ${res.status}`);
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
        marketHint={marketHint}
        message={message}
        preview={previewCurrent && preview.data ? previewText(preview.data) : undefined}
        cashWarning={previewCurrent && preview.data ? negativeCashWarning(preview.data) : undefined}
        previewError={previewCurrent && preview.error instanceof Error ? preview.error.message : undefined}
        onBook={() => void book()}
        onResolve={() => void resolve()}
        onOpenPicker={() => setPickerOpen(true)}
        heldQty={form.side === "SELL" ? heldQty : null}
        onMax={() => heldQty !== null && set("qty", heldQty)}
        menu={clearMenu}
        isOption={resolvedKind === "option"}
        fxPairInfo={fxPairInfo}
        bondInfo={bondInfo}
        cashInfo={cashInfo}
      />
      {pickerOpen && (
        <SecurityPicker
          sellAccount={form.side === "SELL" ? form.account_id.trim() || DEFAULT_ACCOUNT : undefined}
          onPick={pick}
          onClose={() => setPickerOpen(false)}
        />
      )}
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
