import { useId, useRef, useState, type ReactNode } from "react";

import { cssVar, z } from "../theme/tokens";
import { useDispatch } from "./command";
import { EmptyState, UnavailableState } from "./EmptyState";
import { menuKey, type MenuState } from "./menu";
import { useDelayed, type PanelState } from "./states";

/** A ▾ menu item dispatches its command string (same as typing it), or runs a page-local action. */
export interface MenuItem {
  label: string;
  command?: string;
  onSelect?: () => void;
  /** Link-capable item: a mouse click follows the link; keyboard Enter opens it in a new tab. */
  href?: string;
}

function runItem(item: MenuItem, dispatch: (c: string) => void): void {
  if (item.href) {
    if (typeof window !== "undefined") window.open(item.href, "_blank", "noopener,noreferrer");
    return;
  }
  if (item.onSelect) item.onSelect();
  else if (item.command) dispatch(item.command);
}

export interface PanelProps {
  title: string;
  menu?: MenuItem[];
  state?: PanelState;
  chart?: boolean; // chart panels get a 1px border.panel outline
  flex?: string;
  /** CSS offset for a sticky title (a frozen panel). Undefined keeps the title in flow. */
  stickyTop?: string;
  children?: ReactNode;
}

function Body({ state, children }: { state: PanelState; children?: ReactNode }) {
  const showLoading = useDelayed(state.kind === "loading");
  switch (state.kind) {
    case "loading":
      return showLoading ? <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>Loading…</p> : null;
    case "unavailable":
      return <UnavailableState reason={state.reason} source={state.source} asOf={state.asOf} variant={state.variant} />;
    case "warming_up":
      return <UnavailableState reason={state.reason} source={state.source} asOf={state.asOf} variant="warming_up" />;
    case "empty":
      return <EmptyState message={state.message} />;
    case "error":
      return (
        <>
          <p role="alert" style={{ color: cssVar("text.message"), margin: "4px 8px" }}>
            Request failed: {state.status}. Retrying in {state.retryInS}s.
          </p>
          {children}
        </>
      );
    default:
      return <>{children}</>;
  }
}

/** Amber-headed container for every block of content (components.md, Panel). */
export function Panel({ title, menu = [], state = { kind: "default" }, chart = false, flex, stickyTop, children }: PanelProps) {
  const headingId = useId();
  const menuId = useId();
  const dispatch = useDispatch();
  const button = useRef<HTMLButtonElement>(null);
  const [m, setM] = useState<MenuState>({ open: false, index: 0 });

  const onKey = (e: React.KeyboardEvent) => {
    if (!menu.length) return;
    const [next, action] = menuKey(m, e.key, menu.length);
    if (next !== m) e.preventDefault();
    setM(next);
    if (action.type === "select" && menu[action.index]) runItem(menu[action.index] as MenuItem, dispatch);
    if (action.type !== "none") button.current?.focus();
  };

  return (
    <section
      aria-labelledby={headingId}
      style={{ flex, outline: chart ? `1px solid ${cssVar("border.panel")}` : undefined, position: "relative" }}
    >
      <div
        data-panel-header=""
        style={{
          display: "flex",
          alignItems: "center",
          background: cssVar("bg.panelHeader"),
          color: cssVar("text.onAmber"),
          fontWeight: 700,
          padding: "1px 6px",
          // Anchor the dropdown menu to the header bar (sticky when frozen, relative otherwise).
          position: stickyTop ? "sticky" : "relative",
          ...(stickyTop ? { top: stickyTop, zIndex: m.open ? z.menu : z.sticky } : m.open ? { zIndex: z.menu } : {}),
        }}
      >
        <h2 id={headingId} style={{ font: "inherit", margin: 0, flex: 1 }}>
          {title}
        </h2>
        {menu.length > 0 && (
          <button
            ref={button}
            type="button"
            aria-haspopup="menu"
            aria-expanded={m.open}
            aria-controls={menuId}
            aria-label={`${title} menu`}
            onClick={() => setM({ open: !m.open, index: 0 })}
            onKeyDown={onKey}
            style={{ background: "none", border: 0, color: "inherit", font: "inherit", cursor: "pointer", padding: "0 8px", minWidth: "24px", alignSelf: "stretch" }}
          >
            ▾
          </button>
        )}
        {m.open && (
          <ul
            id={menuId}
            role="menu"
            aria-label={`${title} menu`}
            style={{
              position: "absolute",
              top: "100%",
              right: 0,
              zIndex: z.menu,
              minWidth: "160px",
              whiteSpace: "nowrap",
              fontWeight: 400,
              // Never grow past the viewport; scroll the list itself (not the header) only if it must.
              maxHeight: "calc(100vh - 48px)",
              overflowY: "auto",
              overscrollBehavior: "contain",
              listStyle: "none",
              margin: 0,
              padding: "2px 0",
              background: cssVar("bg.titleBar"),
              border: `1px solid ${cssVar("border.panel")}`,
            }}
          >
            {menu.map((item, i) => (
              <li
                key={item.label}
                role="menuitem"
                aria-selected={i === m.index}
                tabIndex={-1}
                onClick={() => {
                  setM({ open: false, index: i });
                  // A link item's anchor follows the link itself; only commands and actions run here.
                  if (!item.href) runItem(item, dispatch);
                  button.current?.focus();
                }}
                style={{ padding: "3px 12px", cursor: "pointer", color: cssVar(i === m.index ? "text.label" : "text.value") }}
              >
                {item.href ? (
                  <a href={item.href} target="_blank" rel="noopener noreferrer" style={{ color: "inherit" }}>
                    {item.label}
                  </a>
                ) : (
                  item.label
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
      <div style={{ background: cssVar("bg.base") }}>
        <Body state={state}>{children}</Body>
      </div>
    </section>
  );
}
