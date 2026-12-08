import { useId } from "react";

import type { Val } from "../api/val";
import { cssVar } from "../theme/tokens";
import { StaleBadge, VisuallyHidden } from "./states";

export interface ValueCellProps {
  value: Val<string>;
  format: (s: string) => string;
  arrow?: boolean;
  colour?: "sign" | "none";
}

/** Sign of a decimal string, read from its text only. */
export function signOf(s: string): -1 | 0 | 1 {
  const t = s.trim();
  if (!/[1-9]/.test(t)) return 0;
  return t.startsWith("-") ? -1 : 1;
}

/** One formatted value with sign/arrow, colour and status (components.md, ValueCell). */
export function ValueCell({ value, format, arrow = false, colour = "none" }: ValueCellProps) {
  const id = useId();
  if (value === undefined || !("value" in value) || value.value === null) {
    const text = value.status === "unavailable" ? "n/a" : "warming up";
    return (
      <span className="num" style={{ color: cssVar("text.muted") }} title={(((value as { reason?: string } | undefined)?.reason ?? "no data"))} aria-describedby={id}>
        {text}
        <VisuallyHidden id={id}>{(((value as { reason?: string } | undefined)?.reason ?? "no data"))}</VisuallyHidden>
      </span>
    );
  }
  const sign = signOf(value.value);
  const shown = format(value.value);
  const tone = colour === "sign" && sign !== 0 ? (sign > 0 ? "text.up" : "text.down") : "text.value";
  const arrowChar = arrow && sign !== 0 ? (sign > 0 ? "↑" : "↓") : "";
  const spoken = arrowChar ? `${sign > 0 ? "up" : "down"} ${shown.replace(/^[+-]/, "")}` : undefined;
  return (
    <span className="num" style={{ color: cssVar(tone) }} aria-label={spoken}>
      {arrowChar && <span aria-hidden="true">{arrowChar}</span>}
      {shown}
      {value.status === "stale" && <StaleBadge reason={`${(((value as { reason?: string } | undefined)?.reason ?? "no data"))} (as of ${value.as_of})`} />}
    </span>
  );
}
