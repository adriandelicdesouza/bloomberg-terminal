// Wraps every story. Every catalogue story sits inside a frame headed SAMPLE DATA (testing.md, Component catalogue).
import type { ReactNode } from "react";

import { CommandContext } from "../src/design";
import { cssVar } from "../src/theme/tokens";
import { SAMPLE } from "../src/fixtures/sample";
import "../src/theme/tokens.css";

export const Provider = ({ children }: { children: ReactNode }) => (
  <CommandContext.Provider value={() => undefined}>
    <section aria-label={SAMPLE} style={{ border: `2px dashed ${cssVar("border.panel")}`, background: cssVar("bg.base"), padding: 0 }}>
      <div style={{ background: cssVar("bg.titleBar"), color: cssVar("text.message"), fontWeight: 700, padding: "2px 8px", fontSize: "12px" }}>
        {SAMPLE}
      </div>
      <div style={{ padding: "8px" }}>{children}</div>
    </section>
  </CommandContext.Provider>
);
