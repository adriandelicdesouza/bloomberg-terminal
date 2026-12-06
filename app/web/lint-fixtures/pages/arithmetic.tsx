// Lint fixture (not built): each line below must be rejected by the no-arithmetic-on-Val rule.
import type { Val } from "../../src/api/val";

export function bad(a: Extract<Val, { status: "ok" }>) {
  const doubled = a.value * 2;
  const parsed = parseFloat(a.value);
  return [doubled, parsed];
}
