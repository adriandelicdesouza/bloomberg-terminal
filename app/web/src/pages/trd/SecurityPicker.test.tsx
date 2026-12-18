// Static render of the security picker and its magnifier beside the trade form.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { emptyForm, TradeFormView } from "./TrdPage";
import { PICKER_KINDS, SecurityPicker } from "./SecurityPicker";

function renderPicker(): string {
  const client = new QueryClient();
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <SecurityPicker onPick={() => undefined} onClose={() => undefined} />
    </QueryClientProvider>,
  );
}

const formBase = {
  form: emptyForm("2026-12-11"),
  set: () => undefined,
  errors: {},
  booking: false,
  readOnly: false,
  fxHint: "",
  resolved: "",
  message: "",
  onBook: () => undefined,
  onResolve: () => undefined,
};

describe("security picker", () => {
  it("is a modal dialog with a search box and an asset-class filter", () => {
    const html = renderPicker();
    expect(html).toContain('role="dialog"');
    expect(html).toContain('aria-modal="true"');
    expect(html).toContain('aria-label="Search by ticker or name"');
    expect(html).toContain('aria-label="Asset class"');
    expect(html).toContain('aria-label="Securities"');
  });

  it("filters by the kinds the trade form can book, and no metals", () => {
    const values = PICKER_KINDS.map((k) => k.value);
    expect(values).toEqual(["", "equity", "etf", "option", "bond", "fx_pair", "cash"]);
    expect(values).not.toContain("metal");
  });

  it("shows the magnifier beside Security only when the form is given a picker", () => {
    const withPicker = renderToStaticMarkup(<TradeFormView {...formBase} onOpenPicker={() => undefined} />);
    expect(withPicker).toContain('aria-label="Search securities"');
    const without = renderToStaticMarkup(<TradeFormView {...formBase} />);
    expect(without).not.toContain('aria-label="Search securities"');
  });

  it("switches title and hides creation buttons when sellAccount is provided", () => {
    const client = new QueryClient();
    const html = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <SecurityPicker sellAccount="MAIN" onPick={() => undefined} onClose={() => undefined} />
      </QueryClientProvider>,
    );
    expect(html).toContain("Sellable securities (MAIN)");
    expect(html).not.toContain("+ Bond");
    expect(html).not.toContain("+ FX Pair");
    expect(html).not.toContain("+ Cash");
  });
});
