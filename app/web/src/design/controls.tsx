import { useId } from "react";

import { cssVar } from "../theme/tokens";
import { useDispatch } from "./command";

const bare = { background: "none", border: 0, font: "inherit", padding: 0, cursor: "pointer" } as const;

export interface Hint {
  key: string;
  text: string;
  command: string;
}

/** Page-local key list under a chart or at the page bottom. */
export function KeyHints({ hints }: { hints: Hint[] }) {
  const dispatch = useDispatch();
  return (
    <div style={{ background: cssVar("bg.titleBar"), fontSize: "12px", padding: "2px 8px", display: "flex", gap: "14px" }}>
      {hints.map((h) => (
        <button key={h.key} type="button" onClick={() => dispatch(h.command)} style={{ ...bare, color: cssVar("text.secondary") }}>
          <b style={{ color: cssVar("text.label") }}>{h.key}</b> {h.text}
        </button>
      ))}
    </div>
  );
}

export interface ToggleProps {
  label: string;
  on: boolean;
  command: string;
  disabled?: string; // reason when not allowed
}

/** "☑ Label" / "☐ Label" as a pressed button. */
export function Toggle({ label, on, command, disabled }: ToggleProps) {
  const dispatch = useDispatch();
  const tone = disabled ? "text.muted" : on ? "text.value" : "text.secondary";
  return (
    <button
      type="button"
      aria-pressed={on}
      aria-disabled={disabled ? true : undefined}
      title={disabled}
      onClick={() => !disabled && dispatch(command)}
      style={{ ...bare, color: cssVar(tone) }}
    >
      {on ? "☑" : "☐"} {label}
    </button>
  );
}

export interface Option {
  value: string;
  label: string;
}

export interface SelectorProps {
  label: string;
  options: Option[];
  value: string;
  command: (value: string) => string;
  variant: "amber" | "plain";
}

/** Amber axis button (cycles options) or plain radio text. Selections live in the URL (#117). */
export function Selector({ label, options, value, command, variant }: SelectorProps) {
  const dispatch = useDispatch();
  const name = useId();
  if (variant === "amber") {
    const current = options.find((o) => o.value === value) ?? options[0];
    const next = options[(options.indexOf(current as Option) + 1) % options.length];
    return (
      <button
        type="button"
        aria-label={`${label}: ${current?.label ?? ""}`}
        onClick={() => next && dispatch(command(next.value))}
        style={{
          ...bare,
          background: cssVar("bg.panelHeader"),
          color: cssVar("text.onAmber"),
          fontWeight: 700,
          padding: "0 6px",
        }}
      >
        {current?.label} ▾
      </button>
    );
  }
  return (
    <span role="radiogroup" aria-label={label} style={{ display: "inline-flex", gap: "8px" }}>
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          name={name}
          aria-checked={o.value === value}
          onClick={() => dispatch(command(o.value))}
          style={{ ...bare, color: cssVar(o.value === value ? "text.value" : "text.secondary") }}
        >
          {o.value === value ? "●" : "○"} {o.label}
        </button>
      ))}
    </span>
  );
}

export interface FormFieldProps {
  n: number;
  label: string;
  name: string;
  type: "text" | "decimal" | "date" | "select";
  value: string;
  onChange: (value: string) => void;
  options?: Option[];
  error?: string;
  hint?: string;
  required?: boolean;
  onBlur?: () => void;
}

/** Labelled input. Decimal inputs keep the user's string; the browser parses nothing for maths. */
export function FormField({ n, label, name, type, value, onChange, options = [], error, hint, required, onBlur }: FormFieldProps) {
  const id = useId();
  const errId = `${id}-err`;
  const hintId = `${id}-hint`;
  const described = [error && errId, hint && hintId].filter(Boolean).join(" ") || undefined;
  const inputStyle = {
    background: cssVar("bg.input"),
    color: cssVar("text.value"),
    border: `1px solid ${cssVar("border.input")}`,
    borderRadius: 0,
    font: "inherit",
    padding: "1px 4px",
  } as const;
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "2px" }}>
      <label htmlFor={id} style={{ color: cssVar("text.label"), fontSize: "12px" }}>
        {n ? `${n}) ` : ""}
        {label}
      </label>
      {type === "select" ? (
        <select id={id} data-field={n} name={name} value={value} required={required} aria-invalid={error ? true : undefined}
          aria-describedby={described} onChange={(e) => onChange(e.target.value)} style={inputStyle}>
          {options.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
      ) : (
        <input
          id={id}
          data-field={n}
          name={name}
          type={type === "date" ? "date" : "text"}
          inputMode={type === "decimal" ? "decimal" : undefined}
          value={value}
          required={required}
          aria-invalid={error ? true : undefined}
          aria-describedby={described}
          onChange={(e) => onChange(e.target.value)}
          onBlur={onBlur}
          style={inputStyle}
        />
      )}
      {hint && (
        <span id={hintId} style={{ color: cssVar("text.muted"), fontSize: "11px" }}>
          {hint}
        </span>
      )}
      {error && (
        <span id={errId} style={{ color: cssVar("text.message"), fontSize: "12px" }}>
          {error}
        </span>
      )}
    </div>
  );
}
