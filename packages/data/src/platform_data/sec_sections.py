"""Deterministic section extraction and paragraph diffs for 10-K/10-Q (#748).

Stdlib only (``html.parser`` and ``difflib``, O15). No model is involved: the same
input always gives the same paragraphs and the same diff.

Sections:

- ``risk_factors``: Item 1A, ended by Item 1B, 1C or 2 (10-K), or Item 2 / 3 / 4 (10-Q).
- ``mdna``: Item 7 of a 10-K (ended by Item 7A or 8); Item 2 of a 10-Q (ended by
  Item 3 or 4). Per the spec, a 10-Q falls back to Item 2 because Item 7 does not exist.

A table of contents repeats every "Item ..." heading, so each heading has several
candidate starts. The candidate whose section holds the most text wins (earliest on a
tie). A TOC entry is followed straight away by the next TOC entry, so it holds almost
nothing and never wins. Nothing is guessed: a section that is not found is absent from
the result.
"""

from __future__ import annotations

import difflib
import re
from html.parser import HTMLParser
from typing import Any, Final

RISK_FACTORS: Final = "risk_factors"
MDNA: Final = "mdna"
SECTIONS: Final = (RISK_FACTORS, MDNA)

_BLOCK_TAGS: Final = frozenset(
    "p div br tr li ul ol table h1 h2 h3 h4 h5 h6 section article blockquote "
    "center pre hr title".split()
)
_SKIP_TAGS: Final = frozenset({"script", "style", "head"})
_WS = re.compile(r"[\s ​]+")
_PAGE_NUMBER = re.compile(r"^(?:page\s+)?[-–]?\s*(?:\d{1,3}|[ivx]{1,5})\s*[-–]?$", re.I)
_ITEM = re.compile(r"^item\s*(\d{1,2})\s*([a-c])?\b", re.I)


class _Blocks(HTMLParser):
    """Collect text blocks; block-level tags end the current block."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[str] = []
        self._buf: list[str] = []
        self._skip = 0

    def _flush(self) -> None:
        text = _WS.sub(" ", "".join(self._buf)).strip()
        self._buf = []
        if text:
            self.blocks.append(text)

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag in _SKIP_TAGS:
            self._skip += 1
        elif tag in _BLOCK_TAGS:
            self._flush()

    def handle_startendtag(self, tag: str, attrs: Any) -> None:
        if tag in _BLOCK_TAGS:
            self._flush()

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS:
            self._skip = max(0, self._skip - 1)
        elif tag in _BLOCK_TAGS:
            self._flush()

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self._buf.append(data)

    def close(self) -> None:
        super().close()
        self._flush()


def html_blocks(document: str | bytes) -> list[str]:
    """Text blocks of an HTML document, normalised, bare page numbers dropped."""
    if isinstance(document, bytes):
        document = document.decode("utf-8", errors="replace")
    parser = _Blocks()
    parser.feed(document)
    parser.close()
    return [b for b in parser.blocks if not _PAGE_NUMBER.match(b)]


def _item_of(block: str) -> str | None:
    """``"1a"``, ``"7"``, ... when the block opens with an "Item N" heading."""
    m = _ITEM.match(block)
    if m is None:
        return None
    return f"{int(m.group(1))}{(m.group(2) or '').lower()}"


# (start item, end items) per form family and section.
_RULES: Final = {
    "10-K": {RISK_FACTORS: ("1a", {"1b", "1c", "2"}), MDNA: ("7", {"7a", "8"})},
    "10-Q": {RISK_FACTORS: ("1a", {"2", "3", "4", "5", "6"}), MDNA: ("2", {"3", "4"})},
}


def form_family(form: str) -> str | None:
    """``10-K`` for 10-K and 10-K/A, ``10-Q`` for 10-Q and 10-Q/A, else None."""
    base = form.upper().removesuffix("/A")
    return base if base in _RULES else None


def _best_section(blocks: list[str], start: str, ends: set[str]) -> list[str]:
    best: list[str] = []
    best_size = 0
    for i, block in enumerate(blocks):
        if _item_of(block) != start:
            continue
        body: list[str] = []
        for later in blocks[i + 1 :]:
            # A repeat of the start heading ends the section too: a table of contents
            # entry must not swallow the real section that follows it.
            item = _item_of(later)
            if item in ends or item == start:
                break
            body.append(later)
        size = sum(len(p) for p in body)
        if size > best_size:
            best, best_size = body, size
    return best


def extract_sections(document: str | bytes, form: str) -> dict[str, list[str]]:
    """Paragraphs of Item 1A and the MD&A. Sections that are not found are omitted."""
    family = form_family(form)
    if family is None:
        return {}
    blocks = html_blocks(document)
    out: dict[str, list[str]] = {}
    for name, (start, ends) in _RULES[family].items():
        paragraphs = _best_section(blocks, start, ends)
        if paragraphs:
            out[name] = paragraphs
    return out


def diff_paragraphs(old: list[str], new: list[str]) -> dict[str, Any]:
    """Paragraph diff of ``new`` against ``old``.

    ``added`` are paragraphs only in ``new``, ``removed`` only in ``old``. ``hunks``
    list each non-equal opcode as ``{op, old_start, old_end, new_start, new_end}``
    (indexes into the two paragraph lists), so a UI can show the change in place.
    """
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    added: list[str] = []
    removed: list[str] = []
    hunks: list[dict[str, Any]] = []
    unchanged = 0
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op == "equal":
            unchanged += i2 - i1
            continue
        removed.extend(old[i1:i2])
        added.extend(new[j1:j2])
        hunks.append(
            {
                "op": op,
                "old_start": i1,
                "old_end": i2,
                "new_start": j1,
                "new_end": j2,
            }
        )
    return {
        "added": added,
        "removed": removed,
        "added_count": len(added),
        "removed_count": len(removed),
        "unchanged_count": unchanged,
        "hunks": hunks,
    }
