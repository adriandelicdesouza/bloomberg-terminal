import { useEffect, useState } from "react";

import { cssVar } from "../theme/tokens";

export type SessionPhase = "PRE" | "REG" | "AFT" | "OPEN" | "CLSD" | "WKND";

export interface SessionSegment {
  /** Start percentage of 24h day (0..100). */
  startPct: number;
  /** Width percentage of 24h day (0..100). */
  widthPct: number;
  /** CSS variable token for segment fill. */
  color: string;
}

export interface SecuritySession {
  key: "EQ" | "OPT" | "FX";
  label: string;
  phase: SessionPhase;
  /** Progress marker across 0..100% of the 24h ET day. */
  nowPct: number;
  segments: SessionSegment[];
  title: string;
}

export interface TradingSessionsSnapshot {
  etClock: string;
  sessions: SecuritySession[];
}

interface EtParts {
  year: number;
  month: number;
  day: number;
  weekday: number; // 0=Sun..6=Sat
  hour: number;
  minute: number;
}

const ET_FORMATTER = new Intl.DateTimeFormat("en-US", {
  timeZone: "America/New_York",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  weekday: "short",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

const WEEKDAY_MAP: Record<string, number> = {
  Sun: 0,
  Mon: 1,
  Tue: 2,
  Wed: 3,
  Thu: 4,
  Fri: 5,
  Sat: 6,
};

function getEtParts(now: Date): EtParts {
  const parts = ET_FORMATTER.formatToParts(now);
  const map: Record<string, string> = {};
  for (const p of parts) {
    if (p.type !== "literal") map[p.type] = p.value;
  }
  return {
    year: Number(map.year),
    month: Number(map.month),
    day: Number(map.day),
    weekday: WEEKDAY_MAP[map.weekday ?? "Sun"] ?? 0,
    hour: Number(map.hour) % 24,
    minute: Number(map.minute),
  };
}

function easterSunday(year: number): [number, number] {
  const a = year % 19;
  const b = Math.floor(year / 100);
  const c = year % 100;
  const d = Math.floor(b / 4);
  const e = b % 4;
  const f = Math.floor((b + 8) / 25);
  const g = Math.floor((b - f + 1) / 3);
  const h = (19 * a + b - d - g + 15) % 30;
  const i = Math.floor(c / 4);
  const k = c % 4;
  const l = (32 + 2 * e + 2 * i - h - k) % 7;
  const m = Math.floor((a + 11 * h + 22 * l) / 451);
  const month = Math.floor((h + l - 7 * m + 114) / 31);
  const day = ((h + l - 7 * m + 114) % 31) + 1;
  return [month, day];
}

function dateKey(year: number, month: number, day: number): string {
  return `${year}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
}

function nthWeekday(year: number, month: number, targetWeekday: number, n: number): number {
  const firstWd = new Date(Date.UTC(year, month - 1, 1)).getUTCDay();
  const offset = (targetWeekday - firstWd + 7) % 7;
  return 1 + offset + 7 * (n - 1);
}

function lastWeekday(year: number, month: number, targetWeekday: number): number {
  const daysInMonth = new Date(Date.UTC(year, month, 0)).getUTCDate();
  const lastWd = new Date(Date.UTC(year, month - 1, daysInMonth)).getUTCDay();
  const offset = (lastWd - targetWeekday + 7) % 7;
  return daysInMonth - offset;
}

function observedKey(year: number, month: number, day: number, observeSat = true): string | null {
  const wd = new Date(Date.UTC(year, month - 1, day)).getUTCDay();
  if (wd === 6) {
    if (!observeSat) return null;
    const d = new Date(Date.UTC(year, month - 1, day - 1));
    return dateKey(d.getUTCFullYear(), d.getUTCMonth() + 1, d.getUTCDate());
  }
  if (wd === 0) {
    const d = new Date(Date.UTC(year, month - 1, day + 1));
    return dateKey(d.getUTCFullYear(), d.getUTCMonth() + 1, d.getUTCDate());
  }
  return dateKey(year, month, day);
}

function isUsHoliday(year: number, month: number, day: number): boolean {
  const key = dateKey(year, month, day);
  const holidays = new Set<string>();
  const nyd = observedKey(year, 1, 1, false);
  if (nyd) holidays.add(nyd);
  holidays.add(dateKey(year, 1, nthWeekday(year, 1, 1, 3))); // MLK
  holidays.add(dateKey(year, 2, nthWeekday(year, 2, 1, 3))); // Presidents
  const [em, ed] = easterSunday(year);
  const gf = new Date(Date.UTC(year, em - 1, ed - 2));
  holidays.add(dateKey(gf.getUTCFullYear(), gf.getUTCMonth() + 1, gf.getUTCDate()));
  holidays.add(dateKey(year, 5, lastWeekday(year, 5, 1))); // Memorial
  if (year >= 2022) {
    const j = observedKey(year, 6, 19, true);
    if (j) holidays.add(j);
  }
  const j4 = observedKey(year, 7, 4, true);
  if (j4) holidays.add(j4);
  holidays.add(dateKey(year, 9, nthWeekday(year, 9, 1, 1))); // Labor
  holidays.add(dateKey(year, 11, nthWeekday(year, 11, 4, 4))); // Thanksgiving
  const xmas = observedKey(year, 12, 25, true);
  if (xmas) holidays.add(xmas);
  return holidays.has(key);
}

const pctOfDay = (minutes: number) => (minutes / 1440) * 100;

/** Pure calculation of trading session progression for EQ, OPT, and FX in America/New_York. */
export function computeTradingSessions(now: Date = new Date()): TradingSessionsSnapshot {
  const et = getEtParts(now);
  const mins = et.hour * 60 + et.minute;
  const nowPct = pctOfDay(mins);
  const etClock = `${String(et.hour).padStart(2, "0")}:${String(et.minute).padStart(2, "0")} ET`;

  const isWeekday = et.weekday >= 1 && et.weekday <= 5;
  const isTradingDay = isWeekday && !isUsHoliday(et.year, et.month, et.day);

  // US Equities: Pre 04:00-09:30 (240..570), Reg 09:30-16:00 (570..960), After 16:00-20:00 (960..1200)
  let eqPhase: SessionPhase = "CLSD";
  if (isTradingDay) {
    if (mins >= 240 && mins < 570) eqPhase = "PRE";
    else if (mins >= 570 && mins < 960) eqPhase = "REG";
    else if (mins >= 960 && mins < 1200) eqPhase = "AFT";
  }

  // US Options: Reg 09:30-16:00 (570..960)
  const optPhase: SessionPhase = isTradingDay && mins >= 570 && mins < 960 ? "REG" : "CLSD";

  // FX: Sun 17:00 ET (weekday 0, mins >= 1020) through Fri 17:00 ET (weekday 5, mins < 1020)
  let fxOpen = false;
  if (et.weekday === 0) fxOpen = mins >= 1020;
  else if (et.weekday >= 1 && et.weekday <= 4) fxOpen = true;
  else if (et.weekday === 5) fxOpen = mins < 1020;
  const fxPhase: SessionPhase = fxOpen ? "OPEN" : "WKND";

  const fxSegments: SessionSegment[] =
    et.weekday === 6
      ? []
      : et.weekday === 0
        ? [{ startPct: pctOfDay(1020), widthPct: pctOfDay(1440 - 1020), color: cssVar("text.up") }]
        : et.weekday === 5
          ? [{ startPct: 0, widthPct: pctOfDay(1020), color: cssVar("text.up") }]
          : [{ startPct: 0, widthPct: 100, color: cssVar("text.up") }];

  return {
    etClock,
    sessions: [
      {
        key: "EQ",
        label: "EQ",
        phase: eqPhase,
        nowPct,
        segments: isTradingDay
          ? [
              { startPct: pctOfDay(240), widthPct: pctOfDay(570 - 240), color: cssVar("text.warning") },
              { startPct: pctOfDay(570), widthPct: pctOfDay(960 - 570), color: cssVar("text.up") },
              { startPct: pctOfDay(960), widthPct: pctOfDay(1200 - 960), color: cssVar("chart.s3") },
            ]
          : [],
        title: `US Equities: Pre 04:00-09:30, Reg 09:30-16:00, After 16:00-20:00 ET (${eqPhase})`,
      },
      {
        key: "OPT",
        label: "OPT",
        phase: optPhase,
        nowPct,
        segments: isTradingDay
          ? [{ startPct: pctOfDay(570), widthPct: pctOfDay(960 - 570), color: cssVar("text.up") }]
          : [],
        title: `US Options: Regular 09:30-16:00 ET (${optPhase})`,
      },
      {
        key: "FX",
        label: "FX",
        phase: fxPhase,
        nowPct,
        segments: fxSegments,
        title: `Forex: Sun 17:00 - Fri 17:00 ET (${fxPhase})`,
      },
    ],
  };
}

function phaseColor(phase: SessionPhase): string {
  switch (phase) {
    case "REG":
    case "OPEN":
      return cssVar("text.up");
    case "PRE":
    case "AFT":
      return cssVar("text.warning");
    default:
      return cssVar("text.muted");
  }
}

/** Compact top-right trading session progression graphic for TitleBar. */
export function TradingSessions({ now }: { now?: Date }) {
  const [tick, setTick] = useState(() => now ?? new Date());

  useEffect(() => {
    if (now) return undefined;
    const id = setInterval(() => setTick(new Date()), 30_000);
    return () => clearInterval(id);
  }, [now]);

  const snap = computeTradingSessions(now ?? tick);

  return (
    <div
      aria-label="Trading sessions"
      style={{
        display: "flex",
        alignItems: "center",
        gap: "10px",
        fontSize: "11px",
        lineHeight: 1,
        fontVariantNumeric: "tabular-nums",
        padding: "2px 6px",
        background: cssVar("bg.input"),
        borderLeft: `1px solid ${cssVar("border.divider")}`,
        borderRight: `1px solid ${cssVar("border.divider")}`,
      }}
    >
      {snap.sessions.map((s) => (
        <div
          key={s.key}
          title={s.title}
          style={{ display: "flex", alignItems: "center", gap: "4px" }}
        >
          <span style={{ color: cssVar("text.secondary"), fontWeight: 700 }}>{s.label}</span>
          <div
            style={{
              position: "relative",
              width: "54px",
              height: "6px",
              background: cssVar("bg.base"),
              border: `1px solid ${cssVar("border.divider")}`,
              overflow: "hidden",
            }}
          >
            {s.segments.map((seg, idx) => (
              <span
                key={idx}
                style={{
                  position: "absolute",
                  left: `${seg.startPct.toFixed(2)}%`,
                  width: `${seg.widthPct.toFixed(2)}%`,
                  top: 0,
                  bottom: 0,
                  background: seg.color,
                  opacity: 0.75,
                }}
              />
            ))}
            <span
              style={{
                position: "absolute",
                left: `${s.nowPct.toFixed(2)}%`,
                top: 0,
                bottom: 0,
                width: "2px",
                background: cssVar("text.value"),
                transform: "translateX(-1px)",
              }}
            />
          </div>
          <span style={{ color: phaseColor(s.phase), fontWeight: 700, minWidth: "30px" }}>
            {s.phase}
          </span>
        </div>
      ))}
      <span style={{ color: cssVar("text.label"), fontWeight: 500 }}>{snap.etClock}</span>
    </div>
  );
}
