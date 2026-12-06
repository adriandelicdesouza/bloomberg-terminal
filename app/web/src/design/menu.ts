// Keyboard model of the Panel ▾ menu: arrows move, Enter selects, Esc closes (focus returns to ▾).
export interface MenuState {
  open: boolean;
  index: number;
}

export type MenuAction = { type: "none" } | { type: "select"; index: number } | { type: "close" };

export function menuKey(state: MenuState, key: string, size: number): [MenuState, MenuAction] {
  if (!state.open) {
    if (key === "Enter" || key === " " || key === "ArrowDown") return [{ open: true, index: 0 }, { type: "none" }];
    if (key === "ArrowUp") return [{ open: true, index: Math.max(size - 1, 0) }, { type: "none" }];
    return [state, { type: "none" }];
  }
  switch (key) {
    case "ArrowDown":
      return [{ open: true, index: (state.index + 1) % size }, { type: "none" }];
    case "ArrowUp":
      return [{ open: true, index: (state.index - 1 + size) % size }, { type: "none" }];
    case "Home":
      return [{ open: true, index: 0 }, { type: "none" }];
    case "End":
      return [{ open: true, index: size - 1 }, { type: "none" }];
    case "Enter":
      return [{ open: false, index: state.index }, { type: "select", index: state.index }];
    case "Escape":
    case "Tab":
      return [{ open: false, index: state.index }, { type: "close" }];
    default:
      return [state, { type: "none" }];
  }
}
