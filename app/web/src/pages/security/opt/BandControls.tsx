import {
  BANDS,
  BAND_LABEL,
  bandSummary,
  type Band,
  type BandMeta,
} from "./band";

export function BandControls({
  band,
  meta,
  onChange,
}: {
  band: Band;
  meta?: BandMeta | null;
  onChange: (b: Band) => void;
}) {
  return (
    <div
      role="group"
      aria-label="Strike band"
      style={{
        display: "flex",
        gap: "8px",
        alignItems: "center",
        fontSize: "12px",
      }}
    >
      {BANDS.map((b) => (
        <button
          key={b}
          type="button"
          aria-pressed={b === band}
          onClick={() => onChange(b)}
          style={{ font: "inherit", fontWeight: b === band ? 700 : 400 }}
        >
          {BAND_LABEL[b]}
        </button>
      ))}
      {meta && <span data-testid="band-meta">{bandSummary(meta)}</span>}
    </div>
  );
}
