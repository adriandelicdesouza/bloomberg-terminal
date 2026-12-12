// SURF / 3 / 3.n: the vol surface shell (docs/spec/frontend/pages/SEC-SURF.md). Layout, control row,
// sub-tab bodies, side column and the bottom row that every sub-tab shares. View state lives in the URL
// query and changes with replaceState (useQueryParam), so BACK leaves the page and reload restores it.
import { useCallback, useMemo } from "react";

import { fromWire } from "../../../api/val";
import type { Val } from "../../../api/val";
import type { PageProps } from "../../../codes/registry";
import { display } from "../../../api/val";
import { UnavailableState, type PanelState } from "../../../design";
import { ivPct } from "../../../format";
import { useQueryParam, useRowNumbers } from "../../../shell/context";
import { usePageKey } from "../common";
import { secId } from "../shared/query";
import { enc, useApi } from "../shared/request";
import { requestState } from "../shared/state";
import type { DividendsResponse, ExpectedMoveResponse, ExpiriesResponse, IvHvResponse, PricesResponse, RichCheapResponse, RowsResponse, SkewResponse, SmileResponse, SurfaceGridResponse, SurfaceHeader, TermResponse } from "../shared/types";
import { Calculator } from "./Calculator";
import { IvHvPanel, NotBuilt, TermPanel, VolTablePanel } from "./panels";
import { ExpectedMovePanel, SkewHistoryPanel, SkewNowPanel, SmilePanel, SmileTablePanel, TermLargePanel } from "./smile";
import { SurfacePanel } from "./Surface";
import { DividendSourcesPanel, DividendsPanel, EarlyExercisePanel, ForwardInputsPanel, ForwardsPanel, PricesPanel } from "./tables";
import { RichCheapPanel, richCheapRowCommands } from "./RichCheap";

const AXIS_LABEL: Record<string, string> = { mny: "Moneyness", delta: "Delta" };
const SIDES = ["bid", "mid", "ask"] as const;

/** Radio-style text choice for the control row; each click replaces the URL query (no history entry). */
function Choice<T extends string>({ label, options, value, onPick, names }: { label: string; options: readonly T[]; value: string; onPick: (v: T) => void; names: Record<string, string> }) {
  return (
    <span role="radiogroup" aria-label={label} style={{ display: "inline-flex", gap: "6px" }}>
      {options.map((o) => (
        <button key={o} type="button" role="radio" aria-checked={o === value} onClick={() => onPick(o)} style={{ background: "none", border: 0, font: "inherit", padding: 0, cursor: "pointer", color: o === value ? "inherit" : "var(--text-secondary)", fontWeight: o === value ? 700 : 400 }}>
          {o === value ? "●" : "○"} {names[o] ?? o}
        </button>
      ))}
    </span>
  );
}

function ToggleBtn({ label, on, onToggle, disabledReason }: { label: string; on: boolean; onToggle: () => void; disabledReason?: string }) {
  return (
    <button type="button" aria-pressed={on} aria-disabled={disabledReason ? true : undefined} title={disabledReason} disabled={!!disabledReason} onClick={onToggle} style={{ background: "none", border: 0, font: "inherit", padding: 0, cursor: disabledReason ? "not-allowed" : "pointer" }}>
      {on ? "☑" : "☐"} {label}
    </button>
  );
}

/** Header values: each one is shown only when ok, otherwise n/a or the warming-up reason. */
export function HeaderValue({ label, v, fmt }: { label: string; v: Val<string> | undefined; fmt: (s: string) => string }) {
  if (!v) return <span>{label} n/a</span>;
  if (v.status === "warming_up") {
    // The API reason often already names the indicator ("IV rank warming up (4 of 252 days)"). Show it once.
    const text = v.reason.startsWith(label) && v.reason.includes("warming up") ? v.reason : `${label} warming up (${v.reason})`;
    return <span title={v.reason}>{text}</span>;
  }
  return <span title={"reason" in v ? v.reason : undefined}>{label} {display(v, fmt)}</span>;
}

/** Live is the absence of asof: the API takes a date or nothing, never "live". */
function asofQuery(asof: string): string {
  return asof ? `&asof=${enc(asof)}` : "";
}

export function ControlRow({ header, axis, exp, side, asof, onAxis, onExp, onSide, onMatch, onStrikes, onDate, dates, match, strikes }: {
  header: SurfaceHeader | undefined;
  axis: string;
  exp: string;
  side: string;
  asof: string;
  match: boolean;
  strikes: boolean;
  onAxis: (v: string) => void;
  onExp: (v: string) => void;
  onSide: (v: string) => void;
  onMatch: (on: boolean) => void;
  onStrikes: (on: boolean) => void;
  dates: string[];
  onDate: (v: string) => void;
}) {
  return (
    <div role="toolbar" aria-label="Surface controls" style={{ display: "flex", flexWrap: "wrap", gap: "12px", alignItems: "center", padding: "2px 8px", fontSize: "13px" }}>
      <button type="button" onClick={() => onAxis(axis === "mny" ? "delta" : "mny")} aria-label={`Axis: ${AXIS_LABEL[axis] ?? axis}`} style={{ background: "var(--bg-panel-header)", color: "var(--text-on-amber)", fontWeight: 700, border: 0, padding: "0 6px", font: "inherit", cursor: "pointer" }}>
        {AXIS_LABEL[axis] ?? "Moneyness"} ▾
      </button>
      <Choice label="Expiries" options={["listed", "tenors"] as const} value={exp} onPick={onExp} names={{ listed: "Listed Exp", tenors: "Tenors" }} />
      <ToggleBtn label="Local Vol" on={false} onToggle={() => undefined} disabledReason="Local vol needs an arbitrage-free fit (not built)" />
      <ToggleBtn label="Strikes" on={strikes} onToggle={() => onStrikes(!strikes)} />
      <ToggleBtn label="Match Scales" on={match} onToggle={() => onMatch(!match)} />
      <span>
        <HeaderValue label="IV30" v={header && fromWire(header.iv30)} fmt={(s) => ivPct(s)} /> <HeaderValue label="IV rank" v={header && fromWire(header.iv_rank)} fmt={(s) => s} />{" "}
        <HeaderValue label="IV pctl" v={header && fromWire(header.iv_pctl)} fmt={(s) => s} />
      </span>
      <span>Source {header?.source ?? "n/a"}</span>
      <Choice label="Side" options={SIDES} value={side} onPick={onSide} names={{ bid: "Bid", mid: "Mid", ask: "Ask" }} />
      <label>
        Date{" "}
        <select aria-label="Date" value={asof === "" ? "live" : asof} onChange={(e) => onDate(e.target.value === "live" ? "" : e.target.value)} style={{ font: "inherit" }}>
          <option value="live">Live</option>
          {dates.map((d) => (
            <option key={d} value={d}>
              {d}
            </option>
          ))}
        </select>
      </label>
      <span>As of {header?.as_of ?? "n/a"}</span>
    </div>
  );
}

export function SurfPage({ route }: PageProps) {
  const sec = secId(route);
  const sub = route.kind === "security" ? (route.sub ?? "3.2") : "3.2";
  const [axis, setAxis] = useQueryParam("axis", "mny");
  const [exp, setExp] = useQueryParam("exp", "tenors");
  const [side, setSide] = useQueryParam("side", "mid");
  const [asof, setAsof] = useQueryParam("asof", "");
  const [match, setMatch] = useQueryParam("match", "on");
  const [strikes, setStrikes] = useQueryParam("strikes", "off");
  const base = sec ? `/api/surface/${enc(sec)}` : null;
  const storedDates = useApi<{ dates: string[] }>(["surface", sec, "dates"], base ? `${base}/dates` : null);
  const grid = useApi<SurfaceGridResponse>(
    ["surface", sec, { axis, exp, side, asof }],
    // Every sub-tab reads the grid: its header carries the toolbar's IV30, IV rank, IV pctl, source and as-of.
    base ? `${base}?axis=${axis === "mny" ? "moneyness" : axis}&exp=${exp}&side=${side}${asofQuery(asof)}` : null,
  );
  const forwards = useApi<RowsResponse>(["surface", sec, "forwards", asof], base && sub === "3.6" ? `${base}/forwards${asof ? `?asof=${enc(asof)}` : ""}` : null);
  const dividends = useApi<DividendsResponse>(["surface", sec, "dividends"], base && sub === "3.7" ? `${base}/dividends` : null);
  // 3.8 follows the listed expiries (as OPT does); X steps to the next one.
  const [expiryParam, setExpiry] = useQueryParam("expiry", "");
  const expiries = useApi<ExpiriesResponse>(["options", sec, "expiries"], sec && sub === "3.8" ? `/api/options/${enc(sec)}/expiries` : null);
  const expiryDates = useMemo(() => expiries.data?.expiries.map((e) => e.date) ?? [], [expiries.data]);
  const expiry = expiryParam || expiryDates[0] || "";
  const prices = useApi<PricesResponse>(["surface", sec, "prices", expiry, asof], base && sub === "3.8" && expiry ? `${base}/prices?expiry=${enc(expiry)}${asofQuery(asof)}` : null);
  // 3.3: the chosen term plus up to 3 comparison terms (?terms=3M,1M,6M). The smile route is delta-only.
  const [terms] = useQueryParam("terms", "3M,1M,6M");
  const smile = useApi<SmileResponse>(["surface", sec, "smile", terms, asof], base && sub === "3.3" ? `${base}/smile?terms=${enc(terms)}&axis=${axis === "mny" ? "moneyness" : "delta"}${asofQuery(asof)}` : null);
  const skew = useApi<SkewResponse>(["surface", sec, "skew", asof], base && sub === "3.5" ? `${base}/skew?lookback=1Y${asofQuery(asof)}` : null);
  const moves = useApi<ExpectedMoveResponse>(["surface", sec, "expected-move"], base && sub === "3.4" ? `${base}/expected-move` : null);
  const term = useApi<TermResponse>(["surface", sec, "term"], base ? `${base}/term?x=atm${asofQuery(asof)}` : null);
  const ivhv = useApi<IvHvResponse>(["surface", sec, "ivhv"], base ? `${base}/ivhv?lookback=1Y` : null);
  const rich = useApi<RichCheapResponse>(["surface", "richcheap", "holdings,watchlist"], "/api/surface/richcheap?universe=holdings,watchlist");
  // M and E toggle the axis and expiry mode through the same replaceState setters as the controls (SEC-SURF.md, Keys).
  const onKey = useCallback(
    (key: string) => {
      if (key === "M") setAxis(axis === "delta" ? "mny" : "delta");
      if (key === "E") setExp(exp === "listed" ? "tenors" : "listed");
      if (key === "X" && expiryDates.length > 0) setExpiry(expiryDates[(Math.max(0, expiryDates.indexOf(expiry)) + 1) % expiryDates.length] ?? "");
    },
    [axis, exp, setAxis, setExp, expiryDates, expiry, setExpiry],
  );
  usePageKey(onKey);
  const header = grid.data?.header;
  const mainState: PanelState = ((sub === "3.1" || sub === "3.2") && requestState(grid)) || { kind: "default" };
  const termState = requestState(term) ?? { kind: "default" as const };
  const ivhvState = requestState(ivhv) ?? { kind: "default" as const };
  const richState = requestState(rich) ?? { kind: "default" as const };
  // Rows 61-69 of the bottom row: typing the number opens the symbol's SURF, as a click does.
  const richRows = rich.data?.rows;
  const richCommands = useMemo(() => richCheapRowCommands(richRows ?? []), [richRows]);
  useRowNumbers(richCommands);
  // ?calc=<contract> from OPT prefills the calculator (SEC-SURF.md, Option Calculator).
  const [calc] = useQueryParam("calc", "");
  const reqState = (q: Parameters<typeof requestState>[0]): PanelState => requestState(q) ?? { kind: "default" };
  const mainPanel = sub === "3.3" ? (
    <SmilePanel state={reqState(smile)} data={smile.data} expiryLabel={terms.split(",")[0] ?? ""} />
  ) : sub === "3.4" ? (
    <TermLargePanel state={termState} data={term.data} />
  ) : sub === "3.5" ? (
    <SkewHistoryPanel state={reqState(skew)} data={skew.data} />
  ) : sub === "3.6" ? (
    <ForwardsPanel state={reqState(forwards)} data={forwards.data} />
  ) : sub === "3.7" ? (
    <DividendsPanel state={reqState(dividends)} data={dividends.data} />
  ) : sub === "3.8" ? (
    <PricesPanel state={expiry ? reqState(prices) : reqState(expiries)} data={prices.data} expiry={expiry} />
  ) : sub === "3.2" ? (
    <SurfacePanel state={mainState} grid={grid.data} axis={AXIS_LABEL[axis] ?? "Moneyness"} expMode={exp === "listed" ? "Listed Exp" : "Tenors"} />
  ) : sub === "3.1" ? (
    <VolTablePanel state={mainState} grid={grid.data} axis={AXIS_LABEL[axis] ?? "Moneyness"} expMode={exp === "listed" ? "Listed Exp" : "Tenors"} />
  ) : (
    <NotBuilt sub={sub} />
  );
  return (
    <div>
      <ControlRow
        header={header}
        axis={axis}
        exp={exp}
        side={side}
        asof={asof}
        match={match !== "off"}
        strikes={strikes === "on"}
        onAxis={setAxis}
        onExp={setExp}
        onSide={setSide}
        onMatch={(on) => setMatch(on ? "on" : "off")}
        onStrikes={(on) => setStrikes(on ? "on" : "off")}
        dates={storedDates.data?.dates ?? []}
        onDate={setAsof}
      />
      {!sec && <UnavailableState reason="No security selected" />}
      <div style={{ display: "flex", flexWrap: "wrap", gap: "8px", padding: "0 8px" }}>
        <div style={{ display: "flex", flex: "3 1 560px", flexDirection: "column" }}>{mainPanel}</div>
        <div style={{ display: "flex", flex: "2 1 380px", flexDirection: "column", gap: "8px" }}>
          {sub === "3.3" ? (
            <SmileTablePanel state={reqState(smile)} data={smile.data} />
          ) : sub === "3.4" ? (
            <>
              <IvHvPanel state={ivhvState} data={ivhv.data} />
              <ExpectedMovePanel state={reqState(moves)} data={moves.data} />
            </>
          ) : sub === "3.5" ? (
            <SkewNowPanel state={reqState(skew)} data={skew.data} />
          ) : sub === "3.6" ? (
            <ForwardInputsPanel state={reqState(forwards)} data={forwards.data} />
          ) : sub === "3.7" ? (
            <DividendSourcesPanel state={reqState(dividends)} data={dividends.data} />
          ) : sub === "3.8" ? (
            <EarlyExercisePanel />
          ) : (
            <>
              <TermPanel state={termState} term={term.data} />
              <IvHvPanel state={ivhvState} data={ivhv.data} />
            </>
          )}
        </div>
      </div>
      <div style={{ display: "flex", flexWrap: "wrap", gap: "8px", padding: "8px" }}>
        <RichCheapPanel state={richState} rows={rich.data?.rows ?? []} />
        <div style={{ display: "flex", flex: "2 1 380px", flexDirection: "column" }}>
          <Calculator key={`${calc || "none"}|${expiryParam}`} calc={calc || undefined} sec={sec || undefined} expiry={expiryParam || undefined} />
        </div>
      </div>
    </div>
  );
}

export default SurfPage;
