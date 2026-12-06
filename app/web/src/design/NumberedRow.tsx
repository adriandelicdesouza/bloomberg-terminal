import type { ReactNode } from "react";

import { cssVar } from "../theme/tokens";

export interface NumberedRowProps {
  n: number;
  label: string;
  href?: string; // target route for the command; typing NN does the same (registry: #117)
  children?: ReactNode;
}

export function rowNumber(n: number): string {
  return `${String(n).padStart(2, "0")})`;
}

/** A row whose first cell is "NN) Label" (components.md, NumberedRow). */
export function NumberedRow({ n, label, href, children }: NumberedRowProps) {
  const text = `${rowNumber(n)} ${label}`;
  return (
    <tr data-row={n}>
      <th scope="row" style={{ color: cssVar("text.label"), textAlign: "left", fontWeight: 400, padding: "1px 8px" }}>
        {href ? (
          <a href={href} style={{ color: "inherit", textDecoration: "none" }}>
            {text}
          </a>
        ) : (
          text
        )}
      </th>
      {children}
    </tr>
  );
}
