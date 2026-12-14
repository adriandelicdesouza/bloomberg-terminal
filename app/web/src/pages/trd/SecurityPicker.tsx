// Security picker for the trade form: a dialog that lists and filters stored securities,
// so a trade can be booked without knowing the ticker. Search and kind come from the
// API (/api/instruments). Nothing is calculated here; the page only fills the form.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";

import { ApiError, apiFetch, getJson } from "../../api/client";
import { cssVar } from "../../theme/tokens";

export interface PickedSecurity {
  id: number;
  ticker: string;
  name: string;
  kind: string;
  currency: string;
  held_qty?: string;
}

interface InstrumentItem {
  id: number;
  kind: string;
  display_symbol: string;
  name: string;
  native_currency: string;
  /** Latest stored close, its date, and the change on the previous close. Null when absent. */
  last: string | null;
  last_date: string | null;
  change_pct: string | null;
  /** Open long quantity in the selected account when filtering sellable positions. */
  held_qty?: string;
}

interface InstrumentList {
  status: string;
  items: InstrumentItem[];
}

/** Asset classes the trade form can book (matches the API's SUPPORTED_KINDS). */
export const PICKER_KINDS: { value: string; label: string }[] = [
  { value: "", label: "All kinds" },
  { value: "equity", label: "Equity" },
  { value: "etf", label: "ETF" },
  { value: "option", label: "Option" },
  { value: "bond", label: "Bond" },
  { value: "fx_pair", label: "FX pair" },
  { value: "cash", label: "Cash" },
];

/** Sign-aware colour for a change; no colour when the change is unavailable. */
export function changeColor(change: string | null): string {
  if (change === null) return cssVar("text.muted");
  return change.startsWith("-") ? cssVar("text.down") : cssVar("text.up");
}

/** A change as shown: sign, two decimals and a percent sign. Unavailable stays n/a. */
export function formatChange(change: string | null): string {
  if (change === null) return "n/a";
  return `${change.startsWith("-") ? "" : "+"}${change}%`;
}

/** The highlighted security's quote: last close, change and date. Shows what is stored, nothing more. */
function QuoteStrip({ item }: { item: InstrumentItem | undefined }) {
  if (!item) return null;
  const last = item.last ?? "n/a";
  return (
    <div aria-label="Quote" style={{ display: "flex", gap: "12px", flexWrap: "wrap", padding: "6px 8px", border: `1px solid ${cssVar("border.divider")}`, color: cssVar("text.value") }}>
      <span>{item.display_symbol}</span>
      <span>{item.native_currency}</span>
      {item.held_qty && <span style={{ color: cssVar("text.label") }}>held {item.held_qty}</span>}
      <span>last {last}</span>
      <span style={{ color: changeColor(item.change_pct) }}>{formatChange(item.change_pct)}</span>
      <span style={{ color: cssVar("text.muted") }}>{item.last_date ? `close ${item.last_date}` : "no stored close"}</span>
    </div>
  );
}

export function SecurityPicker({ onPick, onClose, sellAccount }: { onPick: (s: PickedSecurity) => void; onClose: () => void; sellAccount?: string }) {
  const queryClient = useQueryClient();
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState("");
  const [active, setActive] = useState(0);
  const [createMode, setCreateMode] = useState<"" | "bond" | "fx_pair" | "cash">("");
  const [creating, setCreating] = useState(false);
  const [createErr, setCreateErr] = useState("");
  const [cashCcy, setCashCcy] = useState("GBP");
  const [bondForm, setBondForm] = useState({
    symbol: "",
    name: "",
    issuer: "US Treasury",
    couponRate: "0.0425",
    freq: "2",
    dayCount: "ACT/ACT",
    issueDate: "2026-05-15",
    maturityDate: "2036-05-15",
    face: "100",
    currency: "USD",
  });
  const [fxBase, setFxBase] = useState("EUR");
  const [fxQuote, setFxQuote] = useState("USD");
  const titleId = useId();
  const searchRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    searchRef.current?.focus();
  }, []);

  const q = query.trim();
  const list = useQuery({
    queryKey: ["security-picker", q, kind, sellAccount ?? ""],
    queryFn: () => {
      const params = new URLSearchParams({ limit: "500" });
      if (q) params.set("q", q);
      if (kind) params.set("kind", kind);
      if (sellAccount) params.set("sellable_in", sellAccount);
      return getJson<InstrumentList>(`/api/instruments?${params.toString()}`);
    },
  });

  const items = list.data?.items ?? [];

  const pick = (item: InstrumentItem) =>
    onPick({
      id: item.id,
      ticker: item.display_symbol,
      name: item.name,
      kind: item.kind,
      currency: item.native_currency,
      held_qty: item.held_qty,
    });

  const createBond = async () => {
    const sym = bondForm.symbol.trim().toUpperCase();
    const rate = bondForm.couponRate.trim();
    const nm = bondForm.name.trim() || `${bondForm.issuer.trim()} ${rate} ${bondForm.maturityDate}`;
    if (!sym || !bondForm.issuer.trim() || !/^\d+(\.\d+)?$/.test(rate)) {
      setCreateErr("Symbol, issuer, and decimal coupon rate (e.g. 0.0425) are required");
      return;
    }
    setCreating(true);
    setCreateErr("");
    try {
      const res = await apiFetch("/api/instruments", {
        method: "POST",
        body: JSON.stringify({
          kind: "bond",
          display_symbol: sym,
          name: nm,
          native_currency: bondForm.currency.trim().toUpperCase() || "USD",
          source: "manual:trd",
          bond_terms: {
            issuer: bondForm.issuer.trim(),
            coupon_rate: rate,
            coupon_frequency: bondForm.freq === "1" ? 1 : bondForm.freq === "4" ? 4 : bondForm.freq === "12" ? 12 : 2,
            day_count: bondForm.dayCount,
            issue_date: bondForm.issueDate,
            maturity_date: bondForm.maturityDate,
            face: bondForm.face.trim() || "100",
            currency: bondForm.currency.trim().toUpperCase() || "USD",
          },
        }),
      });
      const body = (await res.json()) as { item: InstrumentItem };
      await queryClient.invalidateQueries({ queryKey: ["security-picker"] });
      pick(body.item);
    } catch (e) {
      setCreateErr(e instanceof ApiError ? e.message : "Failed to create bond");
    } finally {
      setCreating(false);
    }
  };

  const createFxPair = async (baseRaw?: string, quoteRaw?: string) => {
    const base = (baseRaw ?? fxBase).trim().toUpperCase();
    const quote = (quoteRaw ?? fxQuote).trim().toUpperCase();
    if (base.length !== 3 || quote.length !== 3 || base === quote) {
      setCreateErr("Enter two distinct 3-letter currency codes (e.g. EUR / USD)");
      return;
    }
    setCreating(true);
    setCreateErr("");
    try {
      const res = await apiFetch("/api/instruments", {
        method: "POST",
        body: JSON.stringify({
          kind: "fx_pair",
          display_symbol: `${base}${quote}`,
          name: `${base}/${quote} Spot FX`,
          native_currency: quote,
          base_currency: base,
          quote_currency: quote,
          source: "manual:trd",
        }),
      });
      const body = (await res.json()) as { item: InstrumentItem };
      await queryClient.invalidateQueries({ queryKey: ["security-picker"] });
      pick(body.item);
    } catch (e) {
      setCreateErr(e instanceof ApiError ? e.message : "Failed to create FX pair");
    } finally {
      setCreating(false);
    }
  };

  const createCash = async (ccyRaw?: string) => {
    const ccy = (ccyRaw ?? cashCcy).trim().toUpperCase();
    if (!/^[A-Z]{3}$/.test(ccy)) {
      setCreateErr("Enter a 3-letter currency code (e.g. GBP, JPY, EUR, USD)");
      return;
    }
    setCreating(true);
    setCreateErr("");
    try {
      const res = await apiFetch("/api/instruments", {
        method: "POST",
        body: JSON.stringify({
          kind: "cash",
          display_symbol: ccy,
          name: `${ccy} Cash`,
          native_currency: ccy,
          source: "manual:trd",
        }),
      });
      const body = (await res.json()) as { item: InstrumentItem };
      await queryClient.invalidateQueries({ queryKey: ["security-picker"] });
      pick(body.item);
    } catch (e) {
      setCreateErr(e instanceof ApiError ? e.message : "Failed to create cash currency");
    } finally {
      setCreating(false);
    }
  };

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") {
      e.stopPropagation();
      onClose();
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      setActive((i) => Math.min(i + 1, items.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((i) => Math.max(i - 1, 0));
    } else if (e.key === "Enter" && items[active]) {
      e.preventDefault();
      pick(items[active]);
    }
  };

  const fieldStyle = {
    background: cssVar("bg.input"),
    color: cssVar("text.value"),
    border: `1px solid ${cssVar("border.panel")}`,
    padding: "4px 6px",
    font: "inherit",
  };

  return (
    <div
      role="presentation"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
      style={{ position: "fixed", inset: 0, background: "rgba(0,0,0,0.45)", display: "flex", alignItems: "center", justifyContent: "center", zIndex: 50 }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onKeyDown={onKey}
        style={{ background: cssVar("bg.base"), border: `1px solid ${cssVar("border.panel")}`, width: "min(640px, 92vw)", maxHeight: "80vh", display: "flex", flexDirection: "column", padding: "10px", gap: "8px" }}
      >
        <div id={titleId} style={{ color: cssVar("text.label") }}>
          {sellAccount ? `Sellable securities (${sellAccount})` : "Find security"}
        </div>
        <div style={{ display: "flex", gap: "8px" }}>
          <input
            ref={searchRef}
            aria-label="Search by ticker or name"
            placeholder="Ticker or name"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setActive(0);
            }}
            style={{ ...fieldStyle, flex: 1 }}
          />
          <select aria-label="Asset class" value={kind} onChange={(e) => {
              setKind(e.target.value);
              setActive(0);
            }} style={fieldStyle}>
            {PICKER_KINDS.map((k) => (
              <option key={k.value} value={k.value}>
                {k.label}
              </option>
            ))}
          </select>
          {!sellAccount && (
            <>
              <button
                type="button"
                onClick={() => {
                  setCreateErr("");
                  setCreateMode((m) => (m === "bond" ? "" : "bond"));
                }}
                style={{ ...fieldStyle, cursor: "pointer", color: cssVar("text.label") }}
              >
                + Bond
              </button>
              <button
                type="button"
                onClick={() => {
                  setCreateErr("");
                  setCreateMode((m) => (m === "fx_pair" ? "" : "fx_pair"));
                }}
                style={{ ...fieldStyle, cursor: "pointer", color: cssVar("text.label") }}
              >
                + FX Pair
              </button>
              <button
                type="button"
                onClick={() => {
                  setCreateErr("");
                  setCreateMode((m) => (m === "cash" ? "" : "cash"));
                }}
                style={{ ...fieldStyle, cursor: "pointer", color: cssVar("text.label") }}
              >
                + Cash
              </button>
            </>
          )}
        </div>
        {!sellAccount && createMode === "bond" && (
          <div aria-label="Create bond" style={{ display: "flex", flexDirection: "column", gap: "6px", padding: "8px", border: `1px solid ${cssVar("border.focus")}`, background: cssVar("bg.input") }}>
            <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
              <input aria-label="Bond symbol" placeholder="Symbol (e.g. UST10Y)" value={bondForm.symbol} onChange={(e) => setBondForm((f) => ({ ...f, symbol: e.target.value }))} style={{ ...fieldStyle, width: "120px" }} />
              <input aria-label="Bond issuer" placeholder="Issuer" value={bondForm.issuer} onChange={(e) => setBondForm((f) => ({ ...f, issuer: e.target.value }))} style={{ ...fieldStyle, flex: 1 }} />
              <input aria-label="Coupon rate" placeholder="Coupon (0.0425)" value={bondForm.couponRate} onChange={(e) => setBondForm((f) => ({ ...f, couponRate: e.target.value }))} style={{ ...fieldStyle, width: "110px" }} />
              <select aria-label="Coupon frequency" value={bondForm.freq} onChange={(e) => setBondForm((f) => ({ ...f, freq: e.target.value }))} style={fieldStyle}>
                <option value="2">Semi (2x)</option>
                <option value="1">Annual (1x)</option>
                <option value="4">Quarterly (4x)</option>
                <option value="12">Monthly (12x)</option>
              </select>
              <select aria-label="Day count" value={bondForm.dayCount} onChange={(e) => setBondForm((f) => ({ ...f, dayCount: e.target.value }))} style={fieldStyle}>
                <option value="ACT/ACT">ACT/ACT</option>
                <option value="30/360">30/360</option>
                <option value="ACT/360">ACT/360</option>
                <option value="ACT/365">ACT/365</option>
              </select>
            </div>
            <div style={{ display: "flex", gap: "6px", flexWrap: "wrap", alignItems: "center" }}>
              <input aria-label="Issue date" type="date" value={bondForm.issueDate} onChange={(e) => setBondForm((f) => ({ ...f, issueDate: e.target.value }))} style={fieldStyle} />
              <input aria-label="Maturity date" type="date" value={bondForm.maturityDate} onChange={(e) => setBondForm((f) => ({ ...f, maturityDate: e.target.value }))} style={fieldStyle} />
              <input aria-label="Face value" placeholder="Face" value={bondForm.face} onChange={(e) => setBondForm((f) => ({ ...f, face: e.target.value }))} style={{ ...fieldStyle, width: "70px" }} />
              <input aria-label="Bond currency" placeholder="Ccy" value={bondForm.currency} onChange={(e) => setBondForm((f) => ({ ...f, currency: e.target.value }))} style={{ ...fieldStyle, width: "55px" }} />
              <button type="button" disabled={creating} onClick={() => void createBond()} style={{ ...fieldStyle, cursor: "pointer", color: cssVar("text.up"), fontWeight: 700 }}>
                {creating ? "Creating…" : "Create & Pick"}
              </button>
            </div>
            {createErr && <div style={{ color: cssVar("text.message"), fontSize: "0.9em" }}>{createErr}</div>}
          </div>
        )}
        {!sellAccount && createMode === "fx_pair" && (
          <div aria-label="Create FX pair" style={{ display: "flex", flexDirection: "column", gap: "6px", padding: "8px", border: `1px solid ${cssVar("border.focus")}`, background: cssVar("bg.input") }}>
            <div style={{ display: "flex", gap: "6px", flexWrap: "wrap", alignItems: "center" }}>
              <input aria-label="Base currency" placeholder="Base (EUR)" value={fxBase} onChange={(e) => setFxBase(e.target.value)} style={{ ...fieldStyle, width: "85px" }} />
              <span style={{ color: cssVar("text.muted") }}>/</span>
              <input aria-label="Quote currency" placeholder="Quote (USD)" value={fxQuote} onChange={(e) => setFxQuote(e.target.value)} style={{ ...fieldStyle, width: "85px" }} />
              <button type="button" disabled={creating} onClick={() => void createFxPair()} style={{ ...fieldStyle, cursor: "pointer", color: cssVar("text.up"), fontWeight: 700 }}>
                {creating ? "Creating…" : "Create & Pick"}
              </button>
              {(["EURUSD", "GBPUSD", "USDJPY", "USDCAD"] as const).map((p) => (
                <button key={p} type="button" disabled={creating} onClick={() => void createFxPair(p.slice(0, 3), p.slice(3))} style={{ ...fieldStyle, cursor: "pointer", color: cssVar("text.secondary") }}>
                  {p}
                </button>
              ))}
            </div>
            {createErr && <div style={{ color: cssVar("text.message"), fontSize: "0.9em" }}>{createErr}</div>}
          </div>
        )}
        {!sellAccount && createMode === "cash" && (
          <div aria-label="Create cash currency" style={{ display: "flex", flexDirection: "column", gap: "6px", padding: "8px", border: `1px solid ${cssVar("border.focus")}`, background: cssVar("bg.input") }}>
            <div style={{ display: "flex", gap: "6px", flexWrap: "wrap", alignItems: "center" }}>
              <input aria-label="Cash currency code" placeholder="Ccy (GBP)" value={cashCcy} onChange={(e) => setCashCcy(e.target.value)} style={{ ...fieldStyle, width: "85px" }} />
              <button type="button" disabled={creating} onClick={() => void createCash()} style={{ ...fieldStyle, cursor: "pointer", color: cssVar("text.up"), fontWeight: 700 }}>
                {creating ? "Creating…" : "Create & Pick"}
              </button>
              {(["USD", "EUR", "GBP", "JPY", "CAD", "CHF", "AUD"] as const).map((c) => (
                <button key={c} type="button" disabled={creating} onClick={() => void createCash(c)} style={{ ...fieldStyle, cursor: "pointer", color: cssVar("text.secondary") }}>
                  {c}
                </button>
              ))}
            </div>
            {createErr && <div style={{ color: cssVar("text.message"), fontSize: "0.9em" }}>{createErr}</div>}
          </div>
        )}
        <QuoteStrip item={items[active]} />
        <div style={{ color: cssVar("text.muted"), fontSize: "0.9em" }}>
          {list.isError ? "Lookup unavailable" : list.isLoading ? "Loading…" : `${items.length} shown · arrows to move, Enter to pick, Esc to close`}
        </div>
        <div role="listbox" aria-label="Securities" style={{ overflowY: "auto", flex: 1, minHeight: "200px", border: `1px solid ${cssVar("border.divider")}` }}>
          {items.map((item, i) => (
            <div
              key={item.id}
              role="option"
              aria-selected={i === active}
              tabIndex={-1}
              onMouseEnter={() => setActive(i)}
              onClick={() => pick(item)}
              onKeyDown={(e) => {
                if (e.key === "Enter") pick(item);
              }}
              style={{
                display: "grid",
                gridTemplateColumns: "110px 1fr 70px 60px 90px 80px",
                gap: "8px",
                padding: "3px 8px",
                cursor: "pointer",
                background: i === active ? cssVar("border.divider") : "transparent",
                color: cssVar("text.value"),
              }}
            >
              <span>{item.display_symbol}</span>
              <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{item.name}</span>
              <span style={{ color: cssVar("text.muted") }}>{item.kind}</span>
              <span style={{ color: cssVar("text.muted") }}>{item.native_currency}</span>
              <span style={{ textAlign: "right" }}>{item.held_qty ? `qty ${item.held_qty}` : item.last ?? "n/a"}</span>
              <span style={{ textAlign: "right", color: changeColor(item.change_pct) }}>{item.held_qty ? (item.last ?? "n/a") : formatChange(item.change_pct)}</span>
            </div>
          ))}
          {!list.isLoading && !list.isError && items.length === 0 && (
            <div style={{ padding: "8px", color: cssVar("text.muted"), display: "flex", gap: "8px", alignItems: "center", flexWrap: "wrap" }}>
              <span>{sellAccount ? `No sellable positions in ${sellAccount}.` : "No securities match."}</span>
              {!sellAccount && (
                <>
                  <button type="button" onClick={() => setCreateMode("bond")} style={{ ...fieldStyle, cursor: "pointer", color: cssVar("text.label") }}>
                    + Create Bond
                  </button>
                  <button type="button" onClick={() => setCreateMode("fx_pair")} style={{ ...fieldStyle, cursor: "pointer", color: cssVar("text.label") }}>
                    + Create FX Pair
                  </button>
                  <button type="button" onClick={() => setCreateMode("cash")} style={{ ...fieldStyle, cursor: "pointer", color: cssVar("text.label") }}>
                    + Create Cash
                  </button>
                </>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
