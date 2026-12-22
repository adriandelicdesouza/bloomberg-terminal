# ruff: noqa: E501  (OOXML and PDF object templates are long literal lines)
"""Minimal text PDF writer (stdlib only): Courier, portrait Letter, no compression.

The page is a tear sheet: each report sheet becomes a titled block of fixed-width rows.
"""

from __future__ import annotations

from app.api.export.report import Head, Num, Report

PAGE_W, PAGE_H = 612, 792
MARGIN = 40
FONT_SIZE = 7.5
LEADING = 11
CHAR_W = 0.6 * FONT_SIZE
MAX_CHARS = int((PAGE_W - 2 * MARGIN) / CHAR_W)
TOP_Y = PAGE_H - MARGIN
BOTTOM_Y = MARGIN


def _ascii(text: str) -> str:
    return text.encode("ascii", "replace").decode("ascii")


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _cell_text(cell) -> str:
    if isinstance(cell, Num):
        return cell.text
    if isinstance(cell, Head):
        return cell.text
    return str(cell)


def _sheet_lines(sheet) -> list[tuple[str, bool]]:
    lines: list[tuple[str, bool]] = [(f"== {sheet.name} ==", True)]
    rows = [[_cell_text(c) for c in row] for row in sheet.rows]
    if not rows:
        return lines
    widths = [0] * max(len(r) for r in rows)
    for row in rows:
        for i, text in enumerate(row):
            widths[i] = min(max(widths[i], len(text)), 48)
    for r_idx, row in enumerate(rows):
        bold = any(isinstance(c, Head) for c in sheet.rows[r_idx])
        text = "  ".join(t.ljust(widths[i]) for i, t in enumerate(row)).rstrip()
        for start in range(0, max(len(text), 1), MAX_CHARS):
            lines.append((text[start : start + MAX_CHARS], bold))
    lines.append(("", False))
    return lines


def _paginate(lines: list[tuple[str, bool]]) -> list[list[tuple[str, bool]]]:
    per_page = int((TOP_Y - BOTTOM_Y) / LEADING)
    return [lines[i : i + per_page] for i in range(0, len(lines), per_page)] or [[]]


def _page_stream(lines: list[tuple[str, bool]]) -> bytes:
    ops = ["BT"]
    y = TOP_Y
    for text, bold in lines:
        font = "F2" if bold else "F1"
        ops.append(
            f"/{font} {FONT_SIZE} Tf 1 0 0 1 {MARGIN} {y:.1f} Tm ({_escape(_ascii(text))}) Tj"
        )
        y -= LEADING
    ops.append("ET")
    return "\n".join(ops).encode("ascii")


def write_pdf(report: Report) -> bytes:
    lines: list[tuple[str, bool]] = [
        (f"Valuation report: {report.symbol}", True),
        ("", False),
    ]
    for sheet in report.sheets:
        lines.extend(_sheet_lines(sheet))
    pages = _paginate(lines)

    # Object numbers: 1 catalog, 2 pages, 3 F1, 4 F2, then (page, content) pairs.
    objects: list[bytes] = []
    page_ids = [5 + 2 * i for i in range(len(pages))]
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(
        f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode("ascii")
    )
    objects.append(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>"
    )
    objects.append(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier-Bold /Encoding /WinAnsiEncoding >>"
    )
    for page_lines in pages:
        stream = _page_stream(page_lines)
        objects.append(
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_W} {PAGE_H}] "
                f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {len(objects) + 2} 0 R >>"
            ).encode("ascii")
        )
        objects.append(
            f"<< /Length {len(stream)} >>\nstream\n".encode("ascii")
            + stream
            + b"\nendstream"
        )

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode("ascii") + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii")
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode("ascii")
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode(
        "ascii"
    )
    return bytes(out)
