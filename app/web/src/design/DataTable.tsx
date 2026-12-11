import type { ReactNode } from "react";

import { toVal, type Val } from "../api/val";
import { compareDecimal } from "../format";
import { cssVar, z, type TextToken } from "../theme/tokens";
import { useDispatch } from "./command";
import { rowNumber } from "./NumberedRow";
import { StaleBadge, VisuallyHidden } from "./states";
import { signOf } from "./ValueCell";

export const MAX_ROWS = 500;

export interface Column<R> {
  key: string;
  label: string;
  field: (row: R) => Val<string>;
  format: (s: string) => string;
  align?: "left" | "right";
  sortable?: boolean;
  /** "decimal" sorts by compareDecimal; "text" by string order. */
  sortAs?: "decimal" | "text";
  colour?: "sign" | "flag" | "none";
  /** Muted text (e.g. a feed name). */
  muted?: boolean;
  /** Hover text for the cell (e.g. the full headline behind a truncated one). */
  tooltip?: (row: R) => string | undefined;
  /** The link opens in a new tab (rel="noopener noreferrer"). */
  newTab?: boolean;
  /** For colour "flag": word -> text token (e.g. Rich -> text.down). The word is always printed. */
  flagColours?: Record<string, TextToken>;
  /** Let long text wrap in this column. Off by default, so rows stay one line. */
  wrap?: boolean;
  /** Target of the cell's link; undefined or empty means no link (no empty href). */
  link?: (row: R) => string | undefined;
  /** Click dispatches this command string (same as typing it). */
  command?: (row: R) => string;
  /** Custom content for an ok or stale value (e.g. a sparkline). Sorting still uses `field`. */
  render?: (row: R) => ReactNode;
}

export interface Sort {
  key: string;
  dir: "asc" | "desc";
}

export interface DataTableProps<R> {
  columns: Column<R>[];
  rows: R[];
  caption: string;
  rowNumberStart?: number; // numbered rows: "NN)" prefix on the first column
  sort?: Sort;
  onSort?: (sort: Sort) => void;
  shown?: number; // rows shown so far (MORE appends 500)
  /** Header row stays visible while the page scrolls. On by default; off for option chains. */
  stickyHeader?: boolean;
  /** Offset for a sticky header (default: directly under the frozen top, --frozen-h). */
  stickyTop?: string;
  emptyMessage?: string;
}

interface Indexed<R> {
  row: R;
  n: number; // row number, attached to the row, not its position
}

function sortValue(v: Val<string>): string | null {
  if (v.status !== "ok" && v.status !== "stale") return null;
  return v.value.trim() === "" ? null : v.value;
}

/** Re-order rows the API returned. Values are compared for ordering only; n/a sorts last. */
export function sortRows<R>(rows: Indexed<R>[], column: Column<R>, dir: "asc" | "desc"): Indexed<R>[] {
  const mult = dir === "asc" ? 1 : -1;
  return [...rows].sort((a, b) => {
    const x = sortValue(toVal(column.field(a.row)));
    const y = sortValue(toVal(column.field(b.row)));
    if (x === null || y === null) return x === y ? a.n - b.n : x === null ? 1 : -1;
    const c = column.sortAs === "text" ? (x < y ? -1 : x > y ? 1 : 0) : compareDecimal(x, y);
    return c === 0 ? a.n - b.n : c * mult;
  });
}

function cellTone<R>(column: Column<R>, v: Val<string>): TextToken {
  if (!("value" in v)) return "text.muted";
  if (column.muted) return "text.muted";
  if (column.colour === "sign") {
    const s = signOf(v.value);
    return s > 0 ? "text.up" : s < 0 ? "text.down" : "text.value";
  }
  if (column.colour === "flag") return column.flagColours?.[v.value] ?? "text.value";
  return "text.value";
}

function CommandButton({ command, children }: { command: string; children: ReactNode }) {
  const dispatch = useDispatch();
  return (
    <button type="button" data-cmd={command} onClick={() => dispatch(command)} style={{ background: "none", border: 0, color: "inherit", font: "inherit", padding: 0, cursor: "pointer" }}>
      {children}
    </button>
  );
}

function Cell<R>({ column, row, first, n }: { column: Column<R>; row: R; first: boolean; n?: number }) {
  const v = toVal(column.field(row));
  const align = column.align ?? (first ? "left" : "right");
  let content: ReactNode;
  if (!("value" in v) || v.value === null) {
    content = (
      <span title={("reason" in v ? v.reason : "no data")}>
        {v.status === "unavailable" ? "n/a" : "warming up"}
        <VisuallyHidden>{("reason" in v ? v.reason : "no data")}</VisuallyHidden>
      </span>
    );
  } else {
    const text = column.format(v.value);
    const href = column.link?.(row);
    const command = column.command?.(row);
    content = column.render ? column.render(row) : command ? (
      <CommandButton command={command}>{text}</CommandButton>
    ) : href ? (
      <a href={href} style={{ color: "inherit" }} {...(column.newTab ? { target: "_blank", rel: "noopener noreferrer" } : {})}>
        {text}
      </a>
    ) : (
      text
    );
    // Model marks and rejected quotes keep their value and show an M suffix or a tooltip (PORT.md, Holdings).
    if ((v.flags ?? []).includes("model_mark")) content = <>{content} M</>;
    if (v.status === "stale") content = <>{content}<StaleBadge reason={("reason" in v ? v.reason : "no data")} /></>;
  }
  const style = {
    textAlign: align,
    padding: "1px 8px",
    whiteSpace: "normal",
    overflowWrap: column.wrap ? "anywhere" : "break-word",
    color: cssVar(first && v.status !== "unavailable" && v.status !== "warming_up" ? "text.label" : cellTone(column, v)),
  } as const;
  const flags = "value" in v ? (v.flags ?? []) : [];
  const flagTip = flags.includes("quote_rejected") ? "Quote rejected" : flags.includes("model_mark") ? "Model mark" : undefined;
  const prefix = n !== undefined ? `${rowNumber(n)} ` : "";
  // Tooltip on an ok or stale value: its source and as-of date (the spec's per-cell tooltips); a flag word wins.
  const sourceTip = "value" in v && v.source ? `${v.source}${v.as_of ? ` · as of ${v.as_of}` : ""}` : undefined;
  const tip = flagTip ?? sourceTip ?? ("value" in v ? column.tooltip?.(row) : undefined);
  return first ? (
    <th scope="row" className="num" style={{ ...style, fontWeight: 400 }} title={tip}>
      {prefix}
      {content}
    </th>
  ) : (
    <td className="num" style={style} title={tip}>
      {content}
    </td>
  );
}

/** Every tabular display: a real <table> (components.md, DataTable). */
export function DataTable<R>({
  columns,
  rows,
  caption,
  rowNumberStart,
  sort,
  onSort,
  shown = MAX_ROWS,
  stickyHeader = true,
  stickyTop = "var(--frozen-h, 0px)",
  emptyMessage = "No data",
}: DataTableProps<R>) {
  const indexed = rows.map((row, i) => ({ row, n: (rowNumberStart ?? 1) + i }));
  const active = sort ? columns.find((c) => c.key === sort.key && c.sortable) : undefined;
  const ordered = active && sort ? sortRows(indexed, active, sort.dir) : indexed;
  const visible = ordered.slice(0, shown);
  return (
    // A sticky header sticks to the nearest scrolling ancestor. An overflow-x wrapper would
    // become that ancestor (and clip the sticky row), so the wrapper only scrolls sideways
    // when headers are not sticky.
    <div style={{ overflowX: stickyHeader ? "visible" : "auto", position: "relative" }}>
      <table style={{ borderCollapse: "collapse", width: "100%", lineHeight: 1.2 }}>
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr>
            {columns.map((c, i) => {
              const ariaSort = active?.key === c.key ? (sort?.dir === "asc" ? "ascending" : "descending") : undefined;
              const label = c.sortable && onSort ? (
                <button
                  type="button"
                  onClick={() => onSort({ key: c.key, dir: active?.key === c.key && sort?.dir === "asc" ? "desc" : "asc" })}
                  style={{ background: "none", border: 0, color: "inherit", font: "inherit", padding: 0, cursor: "pointer" }}
                >
                  {c.label}
                  {ariaSort && <span aria-hidden="true">{sort?.dir === "asc" ? " ▲" : " ▼"}</span>}
                </button>
              ) : (
                c.label
              );
              return (
                <th
                  key={c.key}
                  scope="col"
                  aria-sort={ariaSort}
                  style={{
                    background: cssVar("bg.tableHeader"),
                    color: cssVar("text.value"),
                    fontSize: "12px",
                    fontWeight: 500,
                    padding: "2px 8px",
                    whiteSpace: "normal",
                    overflowWrap: "break-word",
                    textAlign: c.align ?? (i === 0 ? "left" : "right"),
                    position: stickyHeader ? "sticky" : undefined,
                    top: stickyHeader ? stickyTop : undefined,
                    zIndex: stickyHeader ? z.sticky : undefined,
                  }}
                >
                  {label}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {visible.length === 0 ? (
            <tr>
              <td colSpan={columns.length} style={{ color: cssVar("text.muted"), padding: "1px 8px" }}>
                {emptyMessage}
              </td>
            </tr>
          ) : (
            visible.map(({ row, n }) => (
              <tr key={n} data-row={n}>
                {columns.map((c, i) => (
                  <Cell key={c.key} column={c} row={row} first={i === 0} n={i === 0 && rowNumberStart !== undefined ? n : undefined} />
                ))}
              </tr>
            ))
          )}
        </tbody>
        {ordered.length > visible.length && (
          <tfoot>
            <tr>
              <td colSpan={columns.length} style={{ color: cssVar("text.muted"), padding: "1px 8px" }}>
                Showing {visible.length} of {ordered.length} · type MORE
              </td>
            </tr>
          </tfoot>
        )}
      </table>
    </div>
  );
}
