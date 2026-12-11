// Security picker for the trade form: a dialog that lists and filters stored securities,
// so a trade can be booked without knowing the ticker. Search and kind come from the
// API (/api/instruments). Nothing is calculated here; the page only fills the form.
import { useQuery } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";

import { getJson } from "../../api/client";
import { cssVar } from "../../theme/tokens";

export interface PickedSecurity {
  id: number;
  ticker: string;
  name: string;
  kind: string;
  currency: string;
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
      <span>last {last}</span>
      <span style={{ color: changeColor(item.change_pct) }}>{formatChange(item.change_pct)}</span>
      <span style={{ color: cssVar("text.muted") }}>{item.last_date ? `close ${item.last_date}` : "no stored close"}</span>
    </div>
  );
}

export function SecurityPicker({ onPick, onClose }: { onPick: (s: PickedSecurity) => void; onClose: () => void }) {
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState("");
  const [active, setActive] = useState(0);
  const titleId = useId();
  const searchRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    searchRef.current?.focus();
  }, []);

  const q = query.trim();
  const list = useQuery({
    queryKey: ["security-picker", q, kind],
    queryFn: () => {
      const params = new URLSearchParams({ limit: "500" });
      if (q) params.set("q", q);
      if (kind) params.set("kind", kind);
      return getJson<InstrumentList>(`/api/instruments?${params.toString()}`);
    },
  });

  const items = list.data?.items ?? [];

  const pick = (item: InstrumentItem) =>
    onPick({ id: item.id, ticker: item.display_symbol, name: item.name, kind: item.kind, currency: item.native_currency });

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
          Find security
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
        </div>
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
              <span style={{ textAlign: "right" }}>{item.last ?? "n/a"}</span>
              <span style={{ textAlign: "right", color: changeColor(item.change_pct) }}>{formatChange(item.change_pct)}</span>
            </div>
          ))}
          {!list.isLoading && !list.isError && items.length === 0 && (
            <div style={{ padding: "8px", color: cssVar("text.muted") }}>No securities match. Add one first, or change the filter.</div>
          )}
        </div>
      </div>
    </div>
  );
}
