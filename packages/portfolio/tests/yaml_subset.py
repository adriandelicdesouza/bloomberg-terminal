"""Minimal YAML reader for the portfolio fixtures (issue #99, reused by #100).

PyYAML is not an approved dependency (O15). This reads the block-mapping,
block-list and flow-mapping subset that the fixtures are written in.
"""

from __future__ import annotations

# --- minimal YAML subset reader -------------------------------------------------------


def _scalar(text: str):
    text = text.strip()
    if text == "":
        return None
    if text.startswith("{") and text.endswith("}"):
        out = {}
        inner = text[1:-1].strip()
        if inner:
            for part in inner.split(","):
                key, _, value = part.partition(":")
                out[key.strip()] = _scalar(value)
        return out
    return text


def load_yaml_subset(text: str):
    lines = []
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        lines.append([len(raw) - len(raw.lstrip()), raw.strip()])

    def parse(pos: int, indent: int):
        if lines[pos][1].startswith("- "):
            out = []
            while (
                pos < len(lines)
                and lines[pos][0] == indent
                and lines[pos][1].startswith("- ")
            ):
                content = lines[pos][1][2:]
                if ": " in content and not content.startswith("{"):
                    # "- key: value" starts a mapping, first key at indent + 2.
                    lines[pos] = [indent + 2, content]
                    value, pos = parse(pos, indent + 2)
                    out.append(value)
                elif content.strip() == "":
                    value, pos = parse(pos + 1, lines[pos + 1][0])
                    out.append(value)
                    continue
                else:
                    out.append(_scalar(content))
                    pos += 1
            return out, pos
        out = {}
        while (
            pos < len(lines)
            and lines[pos][0] == indent
            and not lines[pos][1].startswith("- ")
        ):
            key, _, rest = lines[pos][1].partition(":")
            rest = rest.strip()
            pos += 1
            if rest:
                out[key.strip()] = _scalar(rest)
            elif pos < len(lines) and lines[pos][0] > indent:
                out[key.strip()], pos = parse(pos, lines[pos][0])
            else:
                out[key.strip()] = None
        return out, pos

    value, _ = parse(0, lines[0][0])
    return value
