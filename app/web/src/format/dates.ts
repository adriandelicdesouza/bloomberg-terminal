// Dates and times: stored and sent in UTC (ISO 8601), displayed in America/Toronto.
// Date-only strings ("2026-12-05") are calendar dates and are not shifted by time zone.
export const TZ = "America/Toronto";

const DATE_ONLY = /^(\d{4})-(\d{2})-(\d{2})$/;

const PARTS = new Intl.DateTimeFormat("en-CA", {
  timeZone: TZ,
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

interface Parts {
  y: string;
  m: string;
  d: string;
  hh: string;
  mm: string;
}

function parts(iso: string): Parts {
  if (typeof iso !== "string" || iso === "") return { y: "", m: "", d: "", hh: "", mm: "" };
  const only = DATE_ONLY.exec(iso);
  if (only) return { y: (only[1] ?? ""), m: (only[2] ?? ""), d: (only[3] ?? ""), hh: "00", mm: "00" };
  const t = new Date(iso);
  if (Number.isNaN(t.getTime())) throw new Error(`not an ISO date: ${JSON.stringify(iso)}`);
  const p = Object.fromEntries(PARTS.formatToParts(t).map((x) => [x.type, x.value]));
  return { y: (p.year ?? ""), m: (p.month ?? ""), d: (p.day ?? ""), hh: (p.hour ?? ""), mm: (p.minute ?? "") };
}

/** Tables: YYYY-MM-DD. */
export function date(iso: string): string {
  const p = parts(iso);
  return `${p.y}-${p.m}-${p.d}`;
}

/** Compact: MM/DD/YY. */
export function shortDate(iso: string): string {
  const p = parts(iso);
  return `${p.m}/${p.d}/${p.y.slice(2)}`;
}

/** Times: HH:MM, 24 h, Toronto. */
export function time(iso: string): string {
  const p = parts(iso);
  return `${p.hh}:${p.mm}`;
}

/** Full stamps: YYYY-MM-DD HH:MM ET. */
export function stamp(iso: string): string {
  const p = parts(iso);
  return `${p.y}-${p.m}-${p.d} ${p.hh}:${p.mm} ET`;
}

/** As-of label on daily data: "12/05 close". */
export function closeLabel(iso: string): string {
  const p = parts(iso);
  return `${p.m}/${p.d} close`;
}

export type Delay = "delayed" | "eod";

/** Quote-time suffix: d delayed, e end-of-day close. There is no real-time label. */
export function delaySuffix(kind: Delay): "d" | "e" {
  return kind === "delayed" ? "d" : "e";
}

/** Quote time with its suffix, e.g. "15:42d". */
export function quoteTime(iso: string, kind: Delay): string {
  return `${time(iso)}${delaySuffix(kind)}`;
}
