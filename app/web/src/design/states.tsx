import { useEffect, useState } from "react";

import { cssVar } from "../theme/tokens";

/** True once `ms` have passed while `active` stays true (loading shows only after 300 ms). */
export function useDelayed(active: boolean, ms = 300): boolean {
  const [shown, setShown] = useState(false);
  useEffect(() => {
    if (!active) return undefined;
    const t = setTimeout(() => setShown(true), ms);
    return () => {
      clearTimeout(t);
      setShown(false);
    };
  }, [active, ms]);
  return active && shown;
}

export function VisuallyHidden({ id, children }: { id?: string; children: React.ReactNode }) {
  return (
    <span id={id} className="sr-only">
      {children}
    </span>
  );
}

export function StaleBadge({ reason }: { reason?: string }) {
  return (
    <span
      title={reason}
      style={{
        color: cssVar("text.warning"),
        fontWeight: 700,
        fontSize: "11px",
        marginLeft: "4px",
      }}
    >
      STALE
    </span>
  );
}

/** Panel-level state shared by every data-bearing component (components.md). */
export type PanelState =
  | { kind: "default" }
  | { kind: "loading" }
  | { kind: "unavailable"; reason: string; source?: string; asOf?: string; variant?: UnavailableVariant }
  | { kind: "warming_up"; reason: string; source?: string; asOf?: string }
  | { kind: "error"; status: number | "network"; retryInS: number }
  | { kind: "empty"; message: string };

export type UnavailableVariant = "unavailable" | "not_free" | "non_us_filer";
