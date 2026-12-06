// The shell store (state-and-data.md, "Client state"): useSyncExternalStore, no library.
import { useSyncExternalStore } from "react";

import type { RouteCtx } from "../codes/route";
import type { HistoryEntry } from "./history";

export interface ShellState {
  line: string;
  message: { text: string; kind: "error" | "info" } | null;
  stack: HistoryEntry[];
  idx: number;
  route: RouteCtx;
  recall: string[]; // max 50, newest last
  token: { present: boolean };
}

export const MAX_RECALL = 50;

export function createStore(initial: ShellState) {
  let state = initial;
  const listeners = new Set<() => void>();
  return {
    get: () => state,
    set(patch: Partial<ShellState>) {
      state = { ...state, ...patch };
      for (const l of listeners) l();
    },
    subscribe(l: () => void) {
      listeners.add(l);
      return () => listeners.delete(l);
    },
  };
}

export type Store = ReturnType<typeof createStore>;

export function useStore<T>(store: Store, select: (s: ShellState) => T): T {
  return useSyncExternalStore(store.subscribe, () => select(store.get()), () => select(store.get()));
}

/** Add a typed line to the recall list (no consecutive duplicates). */
export function addRecall(recall: string[], line: string): string[] {
  const t = line.trim();
  if (!t || recall[recall.length - 1] === t) return recall;
  return [...recall, t].slice(-MAX_RECALL);
}

/** Up/Down recall: position -1 is the live line; 0 is the newest recalled line. */
export function recallAt(recall: string[], pos: number): string {
  return pos < 0 ? "" : (recall[recall.length - 1 - pos] ?? "");
}
