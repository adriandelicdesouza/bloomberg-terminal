// Lint fixture (not built): formatting and comparison without arithmetic is allowed.
import { display, type Val } from "../../src/api/val";

export function ok(a: Val) {
  return display(a, (v: string) => `${v}%`);
}
