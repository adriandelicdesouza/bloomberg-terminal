// The DCF inputs as a grid: one row per input, with the filed value beside the value in use.
// Keys: Enter commits and moves to the next row; ArrowUp/ArrowDown move between rows; Escape restores the value
// the field had when it was focused. Each row has a reset to its filed value.
import { useRef, type KeyboardEvent } from "react";

import { cssVar } from "../../../theme/tokens";
import type { WhatIfInput, WhatIfUnit } from "../types";
import { inputError } from "./DcfPage";

const UNIT_TEXT: Record<WhatIfUnit, string> = {
  pct: "decimal, 0.085 = 8.5%",
  x: "multiple",
  usd: "USD",
  m: "USD millions",
  year: "year",
};

export interface InputGridProps {
  inputs: WhatIfInput[];
  values: Record<string, string>;
  edited: Record<string, boolean>;
  onChange: (key: string, value: string) => void;
  onReset: (key: string) => void;
  disabled?: boolean;
}

export function InputGrid({ inputs, values, edited, onChange, onReset, disabled }: InputGridProps) {
  const refs = useRef<(HTMLInputElement | null)[]>([]);
  const focusedStart = useRef<Record<string, string>>({});

  const move = (idx: number, delta: number) => {
    const next = refs.current[idx + delta];
    if (next) next.focus();
  };

  const onKey = (idx: number, key: string, e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter") {
      e.preventDefault();
      move(idx, 1);
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      move(idx, 1);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      move(idx, -1);
    } else if (e.key === "Escape") {
      e.preventDefault();
      const start = focusedStart.current[key];
      if (start !== undefined) onChange(key, start);
      e.currentTarget.blur();
    }
  };

  return (
    <table aria-label="DCF inputs" className="num" style={{ width: "100%", borderCollapse: "collapse", fontSize: "13px" }}>
      <thead>
        <tr style={{ textAlign: "left", color: cssVar("text.muted") }}>
          <th scope="col" style={{ width: "28px" }}>#</th>
          <th scope="col">Input</th>
          <th scope="col" style={{ width: "110px" }}>Value</th>
          <th scope="col" style={{ width: "96px" }}>Filed</th>
          <th scope="col" style={{ width: "72px" }}><span className="sr-only">Reset</span></th>
        </tr>
      </thead>
      <tbody>
        {inputs.map((i, idx) => {
          const current = values[i.key] ?? i.value;
          const error = inputError(current);
          const isEdited = edited[i.key] === true;
          return (
            <tr key={i.key} style={{ borderTop: `1px solid ${cssVar("border.divider")}` }}>
              <td>{idx + 1}</td>
              <td>
                <label htmlFor={`dcf-${i.key}`}>{i.label}</label>
                <div style={{ color: cssVar("text.muted"), fontSize: "11px" }}>{UNIT_TEXT[i.unit]}</div>
              </td>
              <td>
                <input
                  id={`dcf-${i.key}`}
                  ref={(el) => {
                    refs.current[idx] = el;
                  }}
                  name={i.key}
                  inputMode="decimal"
                  value={current}
                  disabled={disabled}
                  aria-invalid={error !== undefined}
                  aria-describedby={error ? `dcf-${i.key}-err` : undefined}
                  onFocus={() => {
                    focusedStart.current[i.key] = current;
                  }}
                  onChange={(e) => onChange(i.key, e.target.value)}
                  onKeyDown={(e) => onKey(idx, i.key, e)}
                  style={{ width: "100%", borderColor: error ? cssVar("text.message") : undefined }}
                />
                {error && (
                  <div id={`dcf-${i.key}-err`} role="alert" style={{ color: cssVar("text.message"), fontSize: "11px" }}>
                    {error}
                  </div>
                )}
              </td>
              <td style={{ color: cssVar("text.muted") }}>{i.value}</td>
              <td>
                <button type="button" onClick={() => onReset(i.key)} disabled={!isEdited || disabled} style={{ cursor: "pointer" }}>
                  Reset
                </button>
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
