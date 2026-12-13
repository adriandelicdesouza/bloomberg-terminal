// Token classes of the command grammar (commands.md, "Grammar").
export const ACTIONS = new Set(["BACK", "<", "94", "95", "96"]);
export const TAB_REF = /^[1-9](?:\.[1-9])?$/;
export const ROW_REF = /^[1-9]\d$/;
export const CODE = /^[A-Z][A-Z][A-Z0-9]{0,6}$/;
export const TICKER = /^[A-Z0-9.^=-]{1,12}$/;
export const OCC_OPTION = /^[A-Z]{1,6}\d{6}[CP]\d{8}$/;
export const PAGE_KEY = /^[A-Z0]$/;
/** Exchange codes accepted after a ticker (Bloomberg-style). */
export const EXCHANGES = new Set(["US", "CN", "LN", "GR", "FP", "NA", "SW", "IM", "SM", "JP", "HK", "AU", "SS", "BZ", "MM"]);

/** Trim, upper-case and split on runs of whitespace. */
export function tokens(line: string): string[] {
  const t = line.trim().toUpperCase();
  return t ? t.split(/\s+/) : [];
}
