import { cssVar } from "../theme/tokens";
import type { UnavailableVariant } from "./states";

export function EmptyState({ message }: { message: string }) {
  return <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>{message}</p>;
}

const FIRST_LINE: Record<UnavailableVariant | "warming_up", string> = {
  unavailable: "Unavailable",
  warming_up: "Warming up",
  not_free: "Not available on free data",
  non_us_filer: "No SEC filings — manual input",
};

export interface UnavailableProps {
  reason: string;
  source?: string;
  asOf?: string;
  variant?: UnavailableVariant | "warming_up";
}

/** Fills the panel body; the API's reason is shown verbatim. */
export function UnavailableState({ reason, source, asOf, variant = "unavailable" }: UnavailableProps) {
  const meta = [source && `Source: ${source}`, asOf && `Last good: ${asOf}`].filter(Boolean).join(" · ");
  return (
    <div
      role="status"
      style={{ background: cssVar("bg.unavailable"), color: cssVar("text.muted"), padding: "8px" }}
    >
      <div style={{ fontWeight: 700 }}>{FIRST_LINE[variant]}</div>
      <div>{reason}</div>
      {meta && <div>{meta}</div>}
    </div>
  );
}
