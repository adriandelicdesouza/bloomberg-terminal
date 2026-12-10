// Shell components (components.md, Shell): every value is a SAMPLE DATA fixture.
import { CommandLine, FunctionTabs, MessageArea, StatusBar } from "../src/shell/parts";
import { PortfolioStrip, QuoteStrip, Subtitle, TitleBar, type PortfolioSummary, type QuoteData } from "../src/shell/ChromeParts";
import { unavailable } from "../src/fixtures/sample";
import type { Val } from "../src/api/val";

const noop = () => undefined;
const quote: QuoteData = {
  last: "101.50", change: "+1.20", at: "2026-12-05T20:00:00Z", delay: "eod",
  bid: null, ask: null, volume: "1200000", open: "100.10", high: "102.00", low: "99.80", valueTraded: null,
} as QuoteData;
const summary: PortfolioSummary = {
  nav: "107430.41", dayPnl: "-46.57", dayPct: "-0.04", totalPnl: "7430.41", cash: "72.20",
  positions: "30", asOf: "2026-12-05", rates: [],
};

export default { title: "Shell" };

export const CommandLineEmpty = () => (
  <CommandLine value="" onChange={noop} onKeyDown={noop} message={null} />
);
export const CommandLineError = () => (
  <CommandLine value="FOO" onChange={noop} onKeyDown={noop} message={{ text: "Unknown code FOO (SAMPLE DATA)", kind: "error" }} />
);
export const MessageAreaInfo = () => <MessageArea message={{ text: "Opened PORT", kind: "info" }} />;
export const MessageAreaError = () => <MessageArea message={{ text: "Unknown code FOO", kind: "error" }} />;
export const TitleBarDefault = () => (
  <TitleBar context="AAPL (SAMPLE DATA)" fn="VAL" onBack={noop} onExport={noop} onSettings={noop} exportAvailable />
);
export const TitleBarNoExport = () => (
  <TitleBar context="PORT" fn="PORT" onBack={noop} onExport={noop} onSettings={noop} exportAvailable={false} />
);
export const SubtitleText = () => <Subtitle text="Apple Inc. · NASDAQ (SAMPLE DATA)" />;
export const SubtitleResolving = () => <Subtitle text="" resolving />;
export const QuoteStripOk = () => (
  <QuoteStrip ticker="AAPL" exchange="NASDAQ" currency="USD" quote={{ status: "ok", value: quote, source: "SAMPLE DATA", as_of: "2026-12-05" } as Val<QuoteData>} />
);
export const QuoteStripStale = () => (
  <QuoteStrip ticker="AAPL" exchange="NASDAQ" currency="USD" quote={{ status: "stale", value: quote, source: "SAMPLE DATA", as_of: "2026-12-04" } as Val<QuoteData>} />
);
export const QuoteStripUnavailable = () => (
  <QuoteStrip ticker="AAPL" exchange="NASDAQ" currency="USD" quote={{ status: "unavailable", reason: "no quote stored" } as Val<QuoteData>} />
);
export const QuoteStripLoading = () => <QuoteStrip ticker="AAPL" exchange="NASDAQ" currency="USD" />;
export const PortfolioStripLoading = () => <PortfolioStrip />;
export const PortfolioStripOk = () => (
  <PortfolioStrip summary={{ status: "ok", value: summary, source: "SAMPLE DATA", as_of: "2026-12-05" } as Val<PortfolioSummary>} />
);
export const PortfolioStripUnavailable = () => (
  <PortfolioStrip summary={unavailable("no NAV yet") as Val<PortfolioSummary>} />
);
export const FunctionTabsGlobal = () => (
  <FunctionTabs
    label="Functions"
    active="1"
    onRun={noop}
    tabs={[
      { number: "1", label: "Holdings", route: { kind: "global", code: "PORT", query: "PORT" } },
      { number: "2", label: "Stats", route: { kind: "global", code: "PORT", arg: "2", query: "PORT 2" } },
    ]}
  />
);
export const StatusBarDefault = () => (
  <StatusBar hints={["Enter runs", "Esc clears"]} crumbs={[]} onCrumb={noop} />
);
