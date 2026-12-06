// History model (commands.md, "History"): a pure stack of 50 entries kept in step with the
// browser's history via state.idx (an absolute index). The browser binding is in useShell.
import { label, path, sameRoute, url, type RouteCtx } from "../codes/route";

export const MAX_ENTRIES = 50;

export interface HistoryEntry {
  route: RouteCtx;
  label: string;
}

export type HistoryOp =
  | { op: "push"; url: string; idx: number }
  | { op: "replace"; url: string; idx: number }
  | { op: "back" }
  | { op: "none" }
  | { op: "message"; message: string };

export class HistoryModel {
  stack: HistoryEntry[] = [];
  private base = 0; // absolute index of stack[0]
  private i = 0; // position in stack

  get idx(): number {
    return this.base + this.i;
  }

  get current(): HistoryEntry | undefined {
    return this.stack[this.i];
  }

  /** Reload or deep link: the stack starts with this entry at idx 0. */
  init(route: RouteCtx): HistoryOp {
    this.stack = [{ route, label: label(route) }];
    this.base = 0;
    this.i = 0;
    return { op: "replace", url: url(route), idx: 0 };
  }

  /** Any command that changes route. The current route again is a no-op. */
  navigate(route: RouteCtx): HistoryOp {
    const cur = this.current;
    if (cur && sameRoute(cur.route, route)) return { op: "none" };
    this.stack = this.stack.slice(0, this.i + 1);
    this.stack.push({ route, label: label(route) });
    this.i = this.stack.length - 1;
    if (this.stack.length > MAX_ENTRIES) {
      const drop = this.stack.length - MAX_ENTRIES;
      this.stack = this.stack.slice(drop);
      this.base += drop;
      this.i -= drop;
    }
    return { op: "push", url: url(route), idx: this.idx };
  }

  /** View toggles change only the query: replaceState, no new entry. */
  toggle(query: string): HistoryOp {
    const cur = this.current;
    if (!cur) return { op: "none" };
    const route = { ...cur.route, query };
    this.stack[this.i] = { route, label: cur.label };
    return { op: "replace", url: url(route), idx: this.idx };
  }

  back(): HistoryOp {
    if (this.i === 0) return { op: "message", message: "Nothing to go back to" };
    return { op: "back" };
  }

  /** popstate: follow the browser to entry `idx`, or start over for an unknown entry. */
  pop(idx: number | undefined, route: RouteCtx): void {
    const pos = idx === undefined ? -1 : idx - this.base;
    const at = this.stack[pos];
    if (at && path(at.route) === path(route)) {
      this.i = pos;
      this.stack[pos] = { route, label: at.label };
      return;
    }
    this.stack = [{ route, label: label(route) }];
    this.base = idx ?? 0;
    this.i = 0;
  }

  /** The last five entries before the current one, plus the current one. */
  breadcrumb(): HistoryEntry[] {
    return this.stack.slice(Math.max(0, this.i - 5), this.i + 1);
  }
}
