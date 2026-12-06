import { cssVar, z } from "../theme/tokens";

/** Full-width line at the top of the page body. Not dismissible when it states a system condition. */
export function Banner({ text, kind = "info" }: { text: string; kind?: "info" | "problem" }) {
  return (
    <div
      role={kind === "problem" ? "alert" : "status"}
      style={{
        color: cssVar(kind === "problem" ? "text.message" : "text.muted"),
        background: cssVar("bg.base"),
        borderBottom: `1px solid ${cssVar("border.divider")}`,
        padding: "2px 8px",
        zIndex: z.banner,
      }}
    >
      {text}
    </div>
  );
}

/** Bottom-right toast; the page removes it after 6 s and mirrors it in the MessageArea. */
export function Toast({ text, kind = "info" }: { text: string; kind?: "info" | "error" }) {
  return (
    <div
      role="status"
      style={{
        position: "fixed",
        right: "8px",
        bottom: "8px",
        zIndex: z.toast,
        background: cssVar("bg.base"),
        border: `1px solid ${cssVar("border.panel")}`,
        color: cssVar(kind === "error" ? "text.message" : "text.value"),
        padding: "4px 8px",
      }}
    >
      {text}
    </div>
  );
}

export const TOAST_MS = 6000;
