/** Minimal key-event shape so the logic is testable without a DOM. */
export interface KeyLike {
  key: string;
  ctrlKey: boolean;
  metaKey: boolean;
  altKey: boolean;
  target: EventTarget | { tagName?: string } | null;
  preventDefault: () => void;
}

/**
 * Type-to-focus: a printable key pressed outside a form field focuses the command line.
 * "/" only focuses it; any other character is appended once (the default action is
 * cancelled so the focused input does not insert it a second time).
 * Returns the new line, or null when the event is not captured.
 */
export function captureKey(e: KeyLike, line: string, focus: () => void): string | null {
  const tag = (e.target as { tagName?: string } | null)?.tagName ?? "";
  if (/^(INPUT|SELECT|TEXTAREA)$/.test(tag)) return null;
  if (e.ctrlKey || e.metaKey || e.altKey || e.key.length !== 1) return null;
  e.preventDefault();
  focus();
  return e.key === "/" ? line : line + e.key;
}
