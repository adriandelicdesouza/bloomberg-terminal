// Security tab 5: FA (Financials). docs/spec/frontend/pages/SEC-FA.md.
// Q toggles annual or quarterly, S cycles the statements. Both live in the URL query (commands.md).
import { useCallback } from "react";

import type { Val } from "../../../api/val";
import { DataTable, KeyHints, Panel, type Column } from "../../../design";
import { count, price, ratio, pct, usdMillions } from "../../../format";
import { cssVar } from "../../../theme/tokens";
import type { PageProps } from "../../../codes/registry";
import type { Command } from "../../../codes/route";
import { useRowNumbers, useShellApi } from "../../../shell/context";
import { ONE_HOUR, mapVal, panelState, queryWith, useSecData, useSecurityId, usePageKey } from "../common";
import type { FaCell, FaLine, OwnershipSummary, RatioRow, Ratios, RestatementCell, RestatementItem, Restatements, Statement, Statements } from "../types";

export type Period = "annual" | "quarterly";
export type StatementFilter = "all" | Statement;

const STATEMENT_ORDER: StatementFilter[] = ["income", "balance", "cashflow", "all"];
const STATEMENT_TITLE: Record<Statement, string> = { income: "Income statement", balance: "Balance sheet", cashflow: "Cash flow" };
const HINTS = [
  { key: "Q", text: "annual / quarterly", command: "Q" },
  { key: "S", text: "statement", command: "S" },
  { key: "11-93", text: "open filing", command: "11" },
];

const plain = (s: string) => s;

/** Financial lines: millions, except per-share lines in price format. Values are formatted, never computed. */
export function amountFormat(line: FaLine): (s: string) => string {
  if (PER_SHARE.test(`${line.key} ${line.label}`)) return price;
  // Share counts are counts, not dollars: shown as whole numbers. Dollar lines are converted to millions.
  return SHARE_COUNT.test(`${line.key} ${line.label}`) ? count : usdMillions;
}

/** Header unit: dollar lines are shown in millions, so a bare "USD" becomes "USD m". */
export function statementUnit(body: { unit: string; currency: string } | undefined | null): string {
  if (!body) return "USD m";
  return body.unit === body.currency ? `${body.currency} m` : `${body.unit} (${body.currency})`;
}

/** Row label with its unit when it is not the table's USD millions: per-share in USD, share counts in raw shares. */
export function unitLabel(line: FaLine): string {
  const k = `${line.key} ${line.label}`;
  if (PER_SHARE.test(k)) return `${line.label} (USD per share)`;
  if (SHARE_COUNT.test(k)) return `${line.label} (shares, raw)`;
  return line.label;
}

const PER_SHARE = /per[ _-]?share|\beps\b/i;
const SHARE_COUNT = /shares/i;

function cellVal(cell: FaCell | undefined, fmt: (s: string) => string): Val<string> {
  if (!cell) return { status: "unavailable", reason: "not reported in this filing" };
  const marked = cell.status === "ok" || cell.status === "stale" ? { ...cell, value: cell.conflict ? `${fmt(cell.value)} ≠` : fmt(cell.value) } : cell;
  return marked as Val<string>;
}

/** Tooltip for a restated cell. DataTable's source tooltip wins over column.tooltip, so the badge carries its own title. */
export function restatementTip(r: RestatementCell, fmt: (s: string) => string): string {
  const change = r.pct_change === null ? "" : ` (${pct(r.pct_change)})`;
  const flip = r.sign_flip ? ", sign flip" : "";
  return `${r.material ? "Material restatement" : "Restated"}: ${fmt(r.prior_value)} → ${fmt(r.new_value)}${change}${flip}. ${r.prior.form} ${r.prior.accession} (${r.prior.filed_date}) → ${r.new.form} ${r.new.accession} (${r.new.filed_date})`;
}

export function statementColumns(periods: string[]): Column<FaLine>[] {
  return periods.map((p) => ({
    key: p,
    label: p,
    field: (row: FaLine) => cellVal(row.cells[p], amountFormat(row)),
    format: plain,
    link: (row: FaLine) => row.cells[p]?.filing_url,
    newTab: true,
    // Restated cells get a badge; the value text and its filing link are kept.
    render: (row: FaLine) => {
      const cell = row.cells[p];
      if (!cell || (cell.status !== "ok" && cell.status !== "stale")) return null;
      const fmt = amountFormat(row);
      const text = cell.conflict ? `${fmt(cell.value)} ≠` : fmt(cell.value);
      const body = cell.filing_url ? (
        <a href={cell.filing_url} style={{ color: "inherit" }} target="_blank" rel="noopener noreferrer">
          {text}
        </a>
      ) : (
        text
      );
      const r = cell.restatement;
      if (!r) return body;
      return (
        <>
          {body}{" "}
          <span
            title={restatementTip(r, fmt)}
            aria-label={r.material ? "Material restatement" : "Restated"}
            data-restated={r.material ? "material" : "minor"}
            style={{ fontWeight: r.material ? 700 : 400 }}
          >
            {r.material ? "R!" : "R"}
          </span>
        </>
      );
    },
  }));
}

/** XBRL restatements panel columns: values are API Decimal strings, formatted only. */
export function restatementColumns(): Column<RestatementItem>[] {
  const text = (key: string, label: string, value: (r: RestatementItem) => string, align?: "left"): Column<RestatementItem> => ({
    key,
    label,
    field: (r) => ({ status: "ok", value: value(r), source: r.source, as_of: r.as_of }),
    format: plain,
    ...(align ? { align } : {}),
  });
  return [
    text("tag", "Tag", (r) => r.tag.replace(/^us-gaap:/, ""), "left"),
    text("period", "Period end", (r) => r.period_end),
    text("prior", "Prior", (r) => usdMillions(r.prior_value)),
    text("new", "Restated", (r) => usdMillions(r.new_value)),
    text("delta", "Change", (r) => usdMillions(r.delta)),
    text("pct", "%", (r) => (r.pct_change === null ? "n/a" : pct(r.pct_change))),
    text("flag", "Flag", (r) => (r.sign_flip ? "sign flip" : r.material ? "material" : "minor")),
    text("filings", "Filings", (r) => `${r.prior.form} ${r.prior.filed_date} → ${r.new.form} ${r.new.filed_date}`, "left"),
  ];
}

const RATIO_FORMAT: Record<string, (s: string) => string> = {
  pct,
  ratio: (s) => ratio(s),
  multiple: (s) => ratio(s, true),
  x: (s) => ratio(s, true),
  count9: (s) => `${count(s)}/9`,
};

const OWN_FORMAT: Record<string, (s: string) => string> = {
  shares_outstanding: count,
  institutional_shares: count,
  insider_shares: count,
  institutional_pct: pct,
};

export function ownershipRows(rows: { key: string; label: string; value: Val<string> }[]): { label: string; value: Val<string> }[] {
  return rows.map((r) => ({ label: r.label, value: mapVal(r.value, OWN_FORMAT[r.key] ?? plain) }));
}

export function ratioRows(rows: RatioRow[]): { label: string; value: Val<string> }[] {
  return rows.map((r) => ({ label: r.label, value: mapVal(r.value, RATIO_FORMAT[r.format] ?? plain) }));
}

const RATIO_COLUMNS: Column<{ label: string; value: Val<string> }>[] = [
  { key: "label", label: "Ratio", field: (r) => ({ status: "ok", value: r.label, source: "ratios", as_of: "" }), format: plain, align: "left" },
  { key: "value", label: "Value", field: (r) => r.value, format: plain },
];

export type Years = 5 | 10;

export interface FaViewProps {
  period: Period;
  statements: StatementFilter;
  /** Ten-year history when true (URL `years=10`). Five by default. */
  years?: Years;
  /** The ▾ Data flags list is open (URL `flags=1`). */
  flagsOpen?: boolean;
  data?: Val<Statements>;
  ratios?: Val<Ratios>;
  ownership?: Val<OwnershipSummary>;
  restatements?: Val<Restatements>;
}

function sortedFor(lines: FaLine[], filter: StatementFilter): FaLine[] {
  return lines.filter((l) => filter === "all" || l.statement === filter);
}

export function FaView({ period, statements, years = 5, flagsOpen = false, data, ratios, ownership, restatements }: FaViewProps) {
  const restated = restatements && (restatements.status === "ok" || restatements.status === "stale") ? restatements.value : undefined;
  // The API envelope can itself be unavailable (no SEC facts); show that reason rather than an empty table.
  const restatedDown = restated && restated.status !== "ok" ? (restated.reason ?? "restatements unavailable") : undefined;
  const body = data && (data.status === "ok" || data.status === "stale") ? data.value : undefined;
  const lines = body ? sortedFor(body.lines, statements) : [];
  const groups = (["income", "balance", "cashflow"] as Statement[]).filter((g) => lines.some((l) => l.statement === g));
  const title = `Financials · ${period === "annual" ? "Annual" : "Quarterly"} · SEC ${period === "annual" ? "10-K" : "10-Q"} XBRL (us-gaap) ▾`;
  const ratioView = ratios && (ratios.status === "ok" || ratios.status === "stale") ? ratioRows(ratios.value.rows) : [];
  const ownRows = ownership && (ownership.status === "ok" || ownership.status === "stale") ? ownership.value.rows : [];
  let start = 11;
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: "8px", alignItems: "flex-start" }}>
      <div style={{ flex: "3 1 640px", minWidth: 0 }}>
        <Panel
          title={title}
          menu={[
            { label: "Annual / Quarterly", command: "Q" },
            { label: "Income / Balance / Cash flow / All", command: "S" },
            { label: `Years: ${years === 10 ? "10" : "5"} / ${years === 10 ? "5" : "10"}`, command: "Y" },
          ]}
          state={panelState(data)}
        >
          {groups.map((g) => {
            const gl = lines.filter((l) => l.statement === g);
            const first = start;
            start += gl.length;
            return (
              <div key={g}>
                <p style={{ margin: "4px 8px 0", fontWeight: 700 }}>{STATEMENT_TITLE[g]}</p>
                <DataTable
                  columns={[{ key: "label", label: statementUnit(body), field: (r: FaLine) => ({ status: "ok", value: unitLabel(r), source: "", as_of: "" }), format: plain, align: "left" }, ...statementColumns(body?.periods ?? [])]}
                  rows={gl}
                  caption={`${STATEMENT_TITLE[g]}, ${period}`}
                  rowNumberStart={first}
                  emptyMessage="No lines for this filter"
                />
              </div>
            );
          })}
        </Panel>
      </div>
      <div style={{ flex: "2 1 320px", minWidth: 0, display: "grid", gap: "8px" }}>
        <Panel title="Ratios and Quality ▾" menu={[{ label: "Data flags", command: "F" }]} state={panelState(ratios)}>
          <DataTable columns={RATIO_COLUMNS} rows={ratioView} caption="Ratios and quality" rowNumberStart={31} emptyMessage="No ratios" />
          {flagsOpen && (
            <p style={{ margin: "4px 8px", color: cssVar("text.secondary") }}>
              {ratios && (ratios.status === "ok" || ratios.status === "stale") && ratios.value.flags.length > 0
                ? `Data flags: ${ratios.value.flags.join("; ")}`
                : ratios && (ratios.status === "ok" || ratios.status === "stale")
                  ? "Data flags none"
                  : "Data flags: unavailable until the ratios load"}
            </p>
          )}
        </Panel>
        <Panel title="Ownership and Insiders (SEC 13F / Form 4) ▾" menu={[{ label: "Open OWN", command: "6" }]} state={panelState(ownership)}>
          <DataTable
            columns={RATIO_COLUMNS}
            rows={ownershipRows(ownRows)}
            caption="Ownership and insiders summary"
            rowNumberStart={41}
            emptyMessage="No ownership summary"
          />
        </Panel>
      </div>
      <div style={{ flex: "1 1 100%", minWidth: 0 }}>
        <Panel title="XBRL Restatements (filing-over-filing) ▾" state={panelState(restatements)}>
          {restatedDown ? (
            <p style={{ margin: "4px 8px", color: cssVar("text.secondary") }}>{restatedDown}</p>
          ) : (
            <>
              {restated && (
                <p style={{ margin: "4px 8px", color: cssVar("text.secondary") }}>
                  {`${restated.material_count} material of ${restated.total} revisions`}
                </p>
              )}
              <DataTable
                columns={restatementColumns()}
                rows={restated?.items ?? []}
                caption="XBRL restatements, filing over filing"
                emptyMessage="No restatements found"
              />
            </>
          )}
        </Panel>
      </div>
      <p style={{ width: "100%", margin: 0 }}>
        <KeyHints hints={HINTS} />
      </p>
    </div>
  );
}

/** Row commands: typing NN on FA shows that line's source (the filing link is on the cell). */
export function faRowCommands(data: Val<Statements> | undefined, statements: StatementFilter): Record<number, Command> {
  const out: Record<number, Command> = {};
  if (!data || (data.status !== "ok" && data.status !== "stale")) return out;
  let n = 11;
  for (const g of ["income", "balance", "cashflow"] as Statement[]) {
    for (const l of data.value.lines.filter((x) => x.statement === g && (statements === "all" || statements === g))) {
      const cell = Object.values(l.cells).find((c) => c.status === "ok" || c.status === "stale");
      out[n] = { kind: "info", message: cell?.filing_url ? `${l.label}: ${cell.filing_url}` : `${l.label}: no filing link` };
      n += 1;
    }
  }
  return out;
}

export default function FaPage({ route }: PageProps) {
  const api = useShellApi();
  const query = route.kind === "security" ? route.query : "";
  const period: Period = new URLSearchParams(query).get("period") === "quarterly" ? "quarterly" : "annual";
  const statements = (new URLSearchParams(query).get("statements") ?? "all") as StatementFilter;
  const years: Years = new URLSearchParams(query).get("years") === "10" ? 10 : 5;
  const flagsOpen = new URLSearchParams(query).get("flags") === "1";
  const sec = route.kind === "security" ? route.sec : "";
  const id = useSecurityId(sec);
  const data = useSecData<Statements>(id, `fa-statements-${period}`, (i) => `/api/fa/${i}/statements?period=${period}&statements=all&years=${years}`, ONE_HOUR);
  const ratios = useSecData<Ratios>(id, "fa-ratios", (i) => `/api/fa/${i}/ratios`, ONE_HOUR);
  const ownership = useSecData<OwnershipSummary>(id, "fa-ownership", (i) => `/api/fa/${i}/ownership/summary`, ONE_HOUR);
  const restatements = useSecData<Restatements>(id, "fa-restatements", (i) => `/api/fa/${i}/restatements`, ONE_HOUR);
  useRowNumbers(faRowCommands(data, statements));
  const onKey = useCallback(
    (key: string) => {
      if (key === "Q") api.setQuery(queryWith(query, "period", period === "annual" ? "quarterly" : null));
      if (key === "Y") api.setQuery(queryWith(query, "years", years === 10 ? null : "10"));
      if (key === "F") api.setQuery(queryWith(query, "flags", flagsOpen ? null : "1"));
      if (key === "S") {
        const next = STATEMENT_ORDER[(STATEMENT_ORDER.indexOf(statements) + 1) % STATEMENT_ORDER.length] ?? "all";
        api.setQuery(queryWith(query, "statements", next === "all" ? null : next));
      }
    },
    [api, query, period, statements, years, flagsOpen],
  );
  usePageKey(onKey);
  return <FaView period={period} statements={statements} years={years} flagsOpen={flagsOpen} data={data} ratios={ratios} ownership={ownership} restatements={restatements} />;
}

