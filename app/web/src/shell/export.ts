import type { Val } from "../api/val";

// `95) Export` helpers (FQ7): a page's exportable table as CSV. Values are the API's decimal strings,
// unformatted, with `source` and `as_of` columns, so the file matches what the API returned.

/** A cell's CSV text: the value when the API supplied it, otherwise n/a (never a made-up number). */
export function valCsv(v: Val<string>): string {
  return v.status === "ok" || v.status === "stale" ? v.value : "n/a";
}

/** RFC 4180 field quoting: quote when the field holds a comma, quote, or line break. */
export function csvField(value: string): string {
  return /[",\r\n]/.test(value) ? `"${value.replace(/"/g, '""')}"` : value;
}

export interface CsvTable {
  header: string[];
  rows: string[][];
}

/** CSV text for a table; CRLF line endings per RFC 4180. */
export function toCsv({ header, rows }: CsvTable): string {
  return [header, ...rows].map((r) => r.map(csvField).join(",")).join("\r\n") + "\r\n";
}

/** Safe file name: the page code plus the date, with anything odd replaced by "-". */
export function exportFilename(code: string, asOf: string): string {
  const safe = `${code}-${asOf}`.replace(/[^A-Za-z0-9._-]+/g, "-");
  return `${safe}.csv`;
}

/** Browser download of CSV text. No-op outside a browser. */
export function downloadCsv(filename: string, text: string): void {
  if (typeof document === "undefined") return;
  const url = URL.createObjectURL(new Blob([text], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

/** Browser download of a binary response (PDF or XLSX). No-op outside a browser. */
export function downloadFile(filename: string, blob: Blob): void {
  if (typeof document === "undefined") return;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
