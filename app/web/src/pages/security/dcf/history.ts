// Undo and redo for the DCF input edits. Pure, so the stack rules are unit-tested without a DOM.
// A snapshot is the full set of edited inputs (key -> typed string). Only committed changes are pushed.

export type Edits = Readonly<Record<string, string>>;

export interface History {
  past: readonly Edits[];
  present: Edits;
  future: readonly Edits[];
}

const LIMIT = 100;

export function startHistory(present: Edits = {}): History {
  return { past: [], present, future: [] };
}

/** Record a new state. A no-op change is not recorded, so undo never lands on the same state. */
export function commit(h: History, next: Edits): History {
  if (sameEdits(h.present, next)) return h;
  const past = [...h.past, h.present].slice(-LIMIT);
  return { past, present: next, future: [] };
}

export function undo(h: History): History {
  if (h.past.length === 0) return h;
  const previous = h.past[h.past.length - 1] ?? h.present;
  return { past: h.past.slice(0, -1), present: previous, future: [h.present, ...h.future] };
}

export function redo(h: History): History {
  if (h.future.length === 0) return h;
  const next = h.future[0] ?? h.present;
  return { past: [...h.past, h.present], present: next, future: h.future.slice(1) };
}

export function canUndo(h: History): boolean {
  return h.past.length > 0;
}

export function canRedo(h: History): boolean {
  return h.future.length > 0;
}

function sameEdits(a: Edits, b: Edits): boolean {
  const ka = Object.keys(a);
  const kb = Object.keys(b);
  return ka.length === kb.length && ka.every((k) => Object.prototype.hasOwnProperty.call(b, k) && a[k] === b[k]);
}

/** Remove one key (reset that input to its filed value). */
export function withoutKey(edits: Edits, key: string): Edits {
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(edits)) if (k !== key) out[k] = v;
  return out;
}
