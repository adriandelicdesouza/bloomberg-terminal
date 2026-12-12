// Decimal-string helpers for display. They never convert money or prices to Number: rounding is
// half-even on the digit string, and comparison only orders (docs/spec/frontend/state-and-data.md).

export interface Dec {
  neg: boolean;
  int: string; // digits, no leading zeros except a single "0"
  frac: string; // digits, may be empty
}

const DECIMAL = /^([+-])?(\d*)(?:\.(\d*))?$/;

/** Parse a plain decimal string ("-1234.5600", "+.5", "12"). Throws on anything else. */
export function parseDec(s: string): Dec {
  const m = DECIMAL.exec(s.trim());
  if (!m || (!m[2] && !m[3])) throw new Error(`not a decimal string: ${JSON.stringify(s)}`);
  const int = (m[2] ?? "").replace(/^0+(?=\d)/, "") || "0";
  const frac = m[3] ?? "";
  const neg = m[1] === "-" && /[1-9]/.test(int + frac);
  return { neg, int, frac };
}

export function isZero(d: Dec): boolean {
  return !/[1-9]/.test(d.int + d.frac);
}

function addOne(digits: string): string {
  const out = digits.split("");
  for (let i = out.length - 1; i >= 0; i--) {
    if (out[i] === "9") out[i] = "0";
    else {
      out[i] = String.fromCharCode((out[i] ?? "0").charCodeAt(0) + 1);
      return out.join("");
    }
  }
  return "1" + out.join("");
}

/** Round to `dp` decimals, half to even. A result of zero is never negative. */
export function roundDec(d: Dec, dp: number): Dec {
  const frac = d.frac.padEnd(dp + 1, "0");
  const keep = frac.slice(0, dp);
  const first = frac[dp] ?? "0";
  const rest = frac.slice(dp + 1);
  const digits = d.int + keep;
  const lastOdd = /[13579]$/.test(digits);
  const up = first > "5" || (first === "5" && (/[1-9]/.test(rest) || lastOdd));
  let rounded = up ? addOne(digits) : digits;
  rounded = rounded.padStart(dp + 1, "0");
  const int = rounded.slice(0, rounded.length - dp).replace(/^0+(?=\d)/, "") || "0";
  const out = { neg: d.neg, int, frac: rounded.slice(rounded.length - dp) };
  return { ...out, neg: d.neg && !isZero(out) };
}

/** Move the decimal point left by `places` (divide by 10^places, exactly). */
export function shiftLeft(d: Dec, places: number): Dec {
  const int = d.int.padStart(places + 1, "0");
  const cut = int.length - places;
  return { neg: d.neg, int: int.slice(0, cut).replace(/^0+(?=\d)/, "") || "0", frac: int.slice(cut) + d.frac };
}

/** Move the decimal point right by `places` (multiply by 10^places, exactly). */
export function shiftRight(d: Dec, places: number): Dec {
  const frac = d.frac.padEnd(places, "0");
  return { neg: d.neg, int: (d.int + frac.slice(0, places)).replace(/^0+(?=\d)/, "") || "0", frac: frac.slice(places) };
}

/** A percent-unit decimal string as a fraction string ("24.5" -> "0.245"): a point shift, no arithmetic. */
export function pctToFraction(s: string): string {
  const d = shiftLeft(parseDec(s), 2);
  return `${d.neg ? "-" : ""}${d.int}${d.frac ? `.${d.frac}` : ""}`;
}

/** A fraction string as percent units ("0.245" -> "24.5"). */
export function fractionToPct(s: string): string {
  const d = shiftRight(parseDec(s), 2);
  return `${d.neg ? "-" : ""}${d.int}${d.frac ? `.${d.frac}` : ""}`;
}

export function groupInt(int: string, sep = ","): string {
  return int.replace(/\B(?=(\d{3})+(?!\d))/g, sep);
}

export interface Render {
  dp: number;
  group?: boolean;
  signed?: boolean; // always print + or - (zero unsigned)
  trimZeros?: boolean; // drop trailing fractional zeros
}

/** Round and render a decimal string. */
export function render(s: string, opts: Render): string {
  const r = roundDec(parseDec(s), opts.dp);
  let frac = r.frac;
  if (opts.trimZeros) frac = frac.replace(/0+$/, "");
  const int = opts.group ? groupInt(r.int) : r.int;
  const body = frac ? `${int}.${frac}` : int;
  if (r.neg) return `-${body}`;
  if (opts.signed && !isZero(r)) return `+${body}`;
  return body;
}

/** Order two decimal strings (-1, 0, 1). Ordering only: no arithmetic. */
export function compareDecimal(a: string, b: string): number {
  const x = parseDec(a);
  const y = parseDec(b);
  const sx = isZero(x) ? 0 : x.neg ? -1 : 1;
  const sy = isZero(y) ? 0 : y.neg ? -1 : 1;
  if (sx !== sy) return sx < sy ? -1 : 1;
  if (sx === 0) return 0;
  let mag: number;
  if (x.int.length !== y.int.length) mag = x.int.length < y.int.length ? -1 : 1;
  else {
    const len = Math.max(x.frac.length, y.frac.length);
    const ax = x.int + x.frac.padEnd(len, "0");
    const ay = y.int + y.frac.padEnd(len, "0");
    mag = ax === ay ? 0 : ax < ay ? -1 : 1;
  }
  return sx < 0 ? -mag : mag;
}

/** Exact sum of two decimal strings, as decimal text (no float). Used for keyboard nudges on forecast points. */
export function addDecimal(a: string, b: string): string {
  const x = parseDec(a);
  const y = parseDec(b);
  const scale = Math.max(x.frac.length, y.frac.length);
  const scaled = (d: Dec): bigint => {
    const v = BigInt(d.int + d.frac.padEnd(scale, "0"));
    return d.neg ? -v : v;
  };
  const sum = scaled(x) + scaled(y);
  const negative = sum < BigInt(0);
  const digits = (negative ? -sum : sum).toString().padStart(scale + 1, "0");
  const int = digits.slice(0, digits.length - scale).replace(/^0+(?=\d)/, "");
  const frac = digits.slice(digits.length - scale);
  const body = frac ? `${int}.${frac}` : int;
  return negative && !/^[0.]*$/.test(body) ? `-${body}` : body;
}
