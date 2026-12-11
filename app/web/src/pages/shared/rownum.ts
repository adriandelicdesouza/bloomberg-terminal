/** Index in a list whose first row is numbered `first`, for a typed row number (compared as text). -1 when none. */
export function rowIndex(typed: string, first: number, count: number): number {
  for (let k = 0; k < count; k += 1) if (String(first + k) === typed) return k;
  return -1;
}
