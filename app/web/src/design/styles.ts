// The {text, background} token pairs each component uses. The contrast test (#209) checks that
// every pair is in the allowed table of tokens.md and that no forbidden pair is used.
import type { BgToken, TextToken } from "../theme/tokens";

export type Pair = readonly [TextToken, BgToken];

export const STYLE_PAIRS: Record<string, readonly Pair[]> = {
  Panel: [
    ["text.onAmber", "bg.panelHeader"],
    ["text.value", "bg.base"],
    ["text.muted", "bg.base"],
    ["text.message", "bg.base"],
    ["text.value", "bg.titleBar"], // ▾ menu items
    ["text.label", "bg.titleBar"],
  ],
  NumberedRow: [
    ["text.label", "bg.base"],
    ["text.label", "bg.rowHover"],
  ],
  DataTable: [
    ["text.value", "bg.tableHeader"],
    ["text.label", "bg.tableHeader"],
    ["text.value", "bg.base"],
    ["text.label", "bg.base"],
    ["text.up", "bg.base"],
    ["text.down", "bg.base"],
    ["text.warning", "bg.base"],
    ["text.muted", "bg.base"],
    ["text.value", "bg.rowHover"],
    ["text.label", "bg.rowHover"],
    ["text.muted", "bg.rowHover"],
  ],
  ValueCell: [
    ["text.value", "bg.base"],
    ["text.up", "bg.base"],
    ["text.down", "bg.base"],
    ["text.muted", "bg.base"],
    ["text.warning", "bg.base"],
  ],
  KeyHints: [
    ["text.label", "bg.titleBar"],
    ["text.secondary", "bg.titleBar"],
  ],
  Toggle: [
    ["text.secondary", "bg.base"],
    ["text.value", "bg.base"],
    ["text.muted", "bg.base"],
  ],
  Selector: [
    ["text.onAmber", "bg.panelHeader"],
    ["text.secondary", "bg.base"],
    ["text.value", "bg.base"],
    ["text.value", "bg.titleBar"],
  ],
  FormField: [
    ["text.label", "bg.base"],
    ["text.value", "bg.input"],
    ["text.message", "bg.base"],
    ["text.muted", "bg.base"],
  ],
  Toast: [
    ["text.value", "bg.base"],
    ["text.message", "bg.base"],
  ],
  Banner: [
    ["text.muted", "bg.base"],
    ["text.message", "bg.base"],
  ],
  EmptyState: [["text.muted", "bg.base"]],
  ChromeParts: [
    ["text.onAmber", "bg.contextBlock"],
    ["text.secondary", "bg.titleBar"],
    ["text.action", "bg.titleBar"],
    ["text.onFunction", "bg.functionBlock"],
    ["text.label", "bg.base"],
    ["text.value", "bg.base"],
    ["text.muted", "bg.base"],
    ["text.warning", "bg.base"],
    ["text.up", "bg.base"],
    ["text.down", "bg.base"],
  ],
  SetPage: [
    ["text.label", "bg.base"],
    ["text.value", "bg.input"],
    ["text.message", "bg.base"],
    ["text.value", "bg.base"],
  ],
  UnavailableState: [["text.muted", "bg.unavailable"]],
};
