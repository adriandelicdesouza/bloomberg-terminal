// VAL export (issue 718): the tear sheet (PDF) and valuation workbook (XLSX) from /api/val/{id}/export/{fmt}.
// The server builds both from erp_engine output; the browser only downloads the file it receives.
import { useState } from "react";

import { apiFetch } from "../../../api/client";
import { cssVar } from "../../../theme/tokens";
import { downloadFile } from "../../../shell/export";

export type ValExportFormat = "pdf" | "xlsx";

const FORMATS: { fmt: ValExportFormat; label: string }[] = [
  { fmt: "pdf", label: "PDF tear sheet" },
  { fmt: "xlsx", label: "XLSX valuation" },
];

/** The file name the server sent in Content-Disposition, or a fallback built from the instrument id. */
export function fileNameFrom(disposition: string | null, instrumentId: number, fmt: ValExportFormat): string {
  const match = disposition?.match(/filename="([^"]+)"/);
  return match?.[1] ?? `${instrumentId}-valuation.${fmt}`;
}

export function ValExportButtons({ instrumentId }: { instrumentId: number }) {
  const [message, setMessage] = useState<string | null>(null);
  async function run(fmt: ValExportFormat) {
    setMessage(`Preparing ${fmt.toUpperCase()}...`);
    try {
      const res = await apiFetch(`/api/val/${instrumentId}/export/${fmt}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const name = fileNameFrom(res.headers.get("content-disposition"), instrumentId, fmt);
      downloadFile(name, await res.blob());
      setMessage(`Downloaded ${name}`);
    } catch (err) {
      setMessage(`Export failed: ${err instanceof Error ? err.message : "unknown error"}`);
    }
  }
  return (
    <div style={{ margin: "2px 8px", display: "flex", gap: "12px", flexWrap: "wrap", alignItems: "baseline" }}>
      {FORMATS.map(({ fmt, label }) => (
        <button
          key={fmt}
          type="button"
          data-export={fmt}
          onClick={() => void run(fmt)}
          style={{ background: "none", border: 0, font: "inherit", padding: 0, cursor: "pointer", color: cssVar("text.label") }}
        >
          Export {label}
        </button>
      ))}
      {message && <span role="status" style={{ color: cssVar("text.muted") }}>{message}</span>}
    </div>
  );
}
