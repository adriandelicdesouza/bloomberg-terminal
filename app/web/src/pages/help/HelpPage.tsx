// HELP: Command Codes (docs/spec/frontend/pages/HELP.md). Generated from the registry; no API.
import type { CodeEntry } from "../../codes/registry";
import { registry } from "../../codes/registry";
import { Panel, useDispatch } from "../../design";
import { useQueryParam, useShellApi } from "../../shell/context";
import { cssVar } from "../../theme/tokens";

const KEYS: [string, string][] = [
  ["Enter runs", "the typed line"],
  ["Esc clears / goes back", "Esc on an empty line goes back"],
  ["/ focuses the command line", "printable keys on the page go to it"],
  ["Up/Down recall", "lines typed this session"],
  ["95 export", "exports the page's table as CSV"],
  ["96 settings", "opens SET"],
  ["NN opens row NN", "rows 11 to 93 on the current view"],
  ["n.m opens sub-tab", "for example 3.2 for SURF Smile"],
];

/** The usage column: what is typed, with placeholders for the ticker and argument. `sec` fills <TICKER>. */
export function usageOf(e: CodeEntry, sec = "AAPL"): { text: string; command: string | null } {
  if (e.scope === "security") return { text: e.code === "VAL" ? "<TICKER>" : `<TICKER> ${e.code}`, command: `${sec}${e.code === "VAL" ? "" : ` ${e.code}`}` };
  if (e.args) return { text: `${e.code} ${e.args.text}`, command: null };
  return { text: e.aliases?.length ? `${e.code} / ${e.aliases.join(" / ")}` : e.code, command: e.code };
}

export function openedBy(e: CodeEntry): string {
  return e.status === "planned" ? `${e.help} (planned, ${e.milestone})` : e.help;
}

export interface HelpViewProps {
  entries: CodeEntry[];
  showPlanned?: boolean;
  onTogglePlanned?: () => void;
  sec?: string;
}

export function HelpView({ entries, showPlanned = true, onTogglePlanned, sec = "AAPL" }: HelpViewProps) {
  const dispatch = useDispatch();
  const shown = showPlanned ? entries : entries.filter((e) => e.status !== "planned");
  const menu = onTogglePlanned ? [{ label: `Show planned: ${showPlanned ? "on" : "off"}`, onSelect: onTogglePlanned }] : [];
  return (
    <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", padding: "8px" }}>
      <Panel title="Command Codes ▾" menu={menu} flex="999 1 700px">
        <table style={{ borderCollapse: "collapse", width: "100%" }}>
          <caption className="sr-only">Command codes from the registry</caption>
          <thead>
            <tr>
              <th scope="col" style={{ textAlign: "left", padding: "2px 8px", color: cssVar("text.value"), background: cssVar("bg.tableHeader") }}>
                Code
              </th>
              <th scope="col" style={{ textAlign: "left", padding: "2px 8px", color: cssVar("text.value"), background: cssVar("bg.tableHeader") }}>
                Opens
              </th>
            </tr>
          </thead>
          <tbody>
            {shown.map((e) => {
              const u = usageOf(e, sec);
              return (
                <tr key={e.code}>
                  <td style={{ padding: "1px 8px", whiteSpace: "nowrap" }}>
                    {u.command ? (
                      <button
                        type="button"
                        data-cmd={u.command}
                        onClick={() => dispatch(u.command as string)}
                        style={{ background: "none", border: 0, color: cssVar("text.label"), font: "inherit", padding: 0, cursor: "pointer" }}
                      >
                        {u.text}
                      </button>
                    ) : (
                      <span style={{ color: cssVar("text.label") }}>{u.text}</span>
                    )}
                  </td>
                  <td style={{ padding: "1px 8px", color: cssVar(e.status === "planned" ? "text.muted" : "text.value") }}>{openedBy(e)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </Panel>
      <Panel title="Keys" flex="1 1 300px">
        <table style={{ borderCollapse: "collapse", width: "100%" }}>
          <caption className="sr-only">Keyboard keys</caption>
          <tbody>
            {KEYS.map(([k, v]) => (
              <tr key={k}>
                <th scope="row" style={{ textAlign: "left", fontWeight: 400, padding: "1px 8px", color: cssVar("text.label") }}>
                  {k}
                </th>
                <td style={{ padding: "1px 8px", color: cssVar("text.secondary") }}>{v}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Panel>
    </div>
  );
}

/** Show planned: on / off is page state in the `planned` query (on by default, so it is left out of the URL). */
export function HelpPage() {
  const [planned, setPlanned] = useQueryParam("planned", "on");
  const { route } = useShellApi();
  const sec = route.kind === "security" ? route.sec : "AAPL";
  return (
    <HelpView
      entries={registry.all()}
      showPlanned={planned !== "off"}
      onTogglePlanned={() => setPlanned(planned === "off" ? "on" : "off")}
      sec={sec}
    />
  );
}

export default HelpPage;
