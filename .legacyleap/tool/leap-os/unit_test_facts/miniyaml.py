"""Read adapter manifests (YAML). Uses PyYAML when it is installed, otherwise a small subset reader.

The subset: block maps, block lists ("- "), nested combinations, quoted and plain scalars, inline
[a, b] lists and {a: b} maps, "|" and ">" block scalars, "#" comments, true/false/null and numbers.
Anchors, tags, multi-document files and multi-line flow collections are not supported.
"""

from __future__ import annotations

import re

try:  # pragma: no cover - depends on the environment
    import yaml as _pyyaml
except Exception:  # pragma: no cover
    _pyyaml = None


class YamlError(ValueError):
    pass


def load_yaml(text: str):
    if _pyyaml is not None:
        try:
            return _pyyaml.safe_load(text)
        except Exception as exc:
            raise YamlError(str(exc))
    return loads(text)


def loads(text: str):
    toks = _tokenize(text)
    if not toks:
        return None
    value, idx = _block(toks, 0, toks[0][0])
    if idx < len(toks):
        raise YamlError(f"unexpected content at line {toks[idx][2]}: {toks[idx][1]!r}")
    return value


# ------------------------------------------------------------------ tokens

def _strip_comment(line: str) -> str:
    out, quote = [], None
    for i, ch in enumerate(line):
        if quote:
            if ch == quote and (quote == "'" or line[i - 1] != "\\"):
                quote = None
        elif ch in "\"'" and (i == 0 or line[i - 1] in " \t[{,:-") :
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            break
        out.append(ch)
    return "".join(out).rstrip()


def _tokenize(text):
    toks = []
    for n, raw in enumerate(text.splitlines(), 1):
        if "\t" in raw[: len(raw) - len(raw.lstrip())]:
            raise YamlError(f"line {n}: tabs are not allowed for indentation")
        line = _strip_comment(raw)
        if not line.strip() or line.strip() == "---":
            continue
        toks.append((len(line) - len(line.lstrip(" ")), line.strip(), n))
    return toks


# ------------------------------------------------------------------ parser

def _is_list_item(content):
    return content == "-" or content.startswith("- ")


def _split_key(content):
    """Return (key, rest) for 'key: rest' or 'key:'; None when content is not a map entry."""
    quote = None
    depth = 0
    for i, ch in enumerate(content):
        if quote:
            if ch == quote:
                quote = None
            continue
        if ch in "\"'":
            quote = ch
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        elif ch == ":" and depth == 0 and (i + 1 == len(content) or content[i + 1] == " "):
            key = content[:i].strip()
            if len(key) >= 2 and key[0] == key[-1] and key[0] in "\"'":
                key = key[1:-1]
            return key, content[i + 1:].strip()
    return None


def _block(toks, i, indent):
    content = toks[i][1]
    if _is_list_item(content):
        return _list(toks, i, indent)
    return _map(toks, i, indent)


def _list(toks, i, indent):
    items = []
    while i < len(toks) and toks[i][0] == indent and _is_list_item(toks[i][1]):
        content = toks[i][1]
        rest = content[1:].lstrip(" ")
        col = indent + (len(content) - len(rest))
        if not rest:
            if i + 1 < len(toks) and toks[i + 1][0] > indent:
                val, i = _block(toks, i + 1, toks[i + 1][0])
            else:
                val, i = None, i + 1
            items.append(val)
        elif _is_list_item(rest) or _split_key(rest) is not None:
            toks[i] = (col, rest, toks[i][2])
            val, i = _block(toks, i, col)
            items.append(val)
        else:
            items.append(_scalar(rest))
            i += 1
    return items, i


def _map(toks, i, indent):
    result = {}
    while i < len(toks) and toks[i][0] == indent and not _is_list_item(toks[i][1]):
        sp = _split_key(toks[i][1])
        if sp is None:
            raise YamlError(f"line {toks[i][2]}: expected 'key: value', got {toks[i][1]!r}")
        key, rest = sp
        if rest in ("|", ">", "|-", ">-", "|+", ">+"):
            val, i = _block_scalar(toks, i + 1, indent, rest[0])
        elif rest:
            val = _scalar(rest)
            i += 1
        elif i + 1 < len(toks) and toks[i + 1][0] > indent:
            val, i = _block(toks, i + 1, toks[i + 1][0])
        elif i + 1 < len(toks) and toks[i + 1][0] == indent and _is_list_item(toks[i + 1][1]):
            val, i = _list(toks, i + 1, indent)
        else:
            val, i = None, i + 1
        result[key] = val
    return result, i


def _block_scalar(toks, i, parent_indent, style):
    lines = []
    base = None
    while i < len(toks) and toks[i][0] > parent_indent:
        if base is None:
            base = toks[i][0]
        lines.append(" " * (toks[i][0] - base) + toks[i][1])
        i += 1
    return (" ".join(lines) if style == ">" else "\n".join(lines)), i


def _split_flow(text):
    parts, depth, quote, cur = [], 0, None, []
    for ch in text:
        if quote:
            cur.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in "\"'":
            quote = ch
            cur.append(ch)
        elif ch in "[{":
            depth += 1
            cur.append(ch)
        elif ch in "]}":
            depth -= 1
            cur.append(ch)
        elif ch == "," and depth == 0:
            parts.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    tail = "".join(cur).strip()
    if tail:
        parts.append(tail)
    return parts


def _scalar(text):
    t = text.strip()
    if t.startswith("[") and t.endswith("]"):
        return [_scalar(p) for p in _split_flow(t[1:-1])]
    if t.startswith("{") and t.endswith("}"):
        out = {}
        for part in _split_flow(t[1:-1]):
            sp = _split_key(part)
            if sp is None:
                raise YamlError(f"bad inline map entry: {part!r}")
            out[sp[0]] = _scalar(sp[1]) if sp[1] else None
        return out
    if len(t) >= 2 and t[0] == t[-1] == '"':
        return bytes(t[1:-1], "utf-8").decode("unicode_escape") if "\\" in t else t[1:-1]
    if len(t) >= 2 and t[0] == t[-1] == "'":
        return t[1:-1].replace("''", "'")
    low = t.lower()
    if low in ("true", "yes"):
        return True
    if low in ("false", "no"):
        return False
    if low in ("null", "~", ""):
        return None
    if re.fullmatch(r"[-+]?[0-9]+", t):
        return int(t)
    if re.fullmatch(r"[-+]?[0-9]*\.[0-9]+", t):
        return float(t)
    return t
