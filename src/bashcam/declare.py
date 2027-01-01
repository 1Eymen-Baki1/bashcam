"""Parse the output of Bash's `declare -p`."""

from __future__ import annotations

import re
from functools import lru_cache

_DQ = rb'"(?:[^"\\]|\\.)*"'
_AQ = rb"\$'(?:[^'\\]|\\.)*'"
_DECL = re.compile(
    rb"declare -(?P<flags>\S+) (?P<name>[A-Za-z_][A-Za-z0-9_]*)"
    rb"(?:=(?P<value>" + _DQ + rb"|" + _AQ + rb"|\((?:" + _DQ + rb"|" + _AQ + rb"|[^\"$()]|\$(?!'))*\)))?\n",
    re.S,
)
_ITEM = re.compile(rb"\[(" + _DQ + rb"|" + _AQ + rb"|[^\]]*)\]=(" + _DQ + rb"|" + _AQ + rb")", re.S)
_DQ_ESC = re.compile(rb'\\([\\"$`\n])')
_AQ_ESC = re.compile(rb"\\(?:([0-7]{1,3})|x([0-9A-Fa-f]{1,2})|(.))", re.S)
_AQ_MAP = {
    b"n": b"\n", b"t": b"\t", b"r": b"\r", b"a": b"\a", b"b": b"\b",
    b"e": b"\x1b", b"E": b"\x1b", b"f": b"\f", b"v": b"\v",
}  # fmt: skip


def _unquote(raw: bytes) -> bytes:
    if raw.startswith(b"$'"):

        def sub(match):
            if match.group(1):
                return bytes([int(match.group(1), 8) & 0xFF])
            if match.group(2):
                return bytes([int(match.group(2), 16)])
            return _AQ_MAP.get(match.group(3), match.group(3))

        return _AQ_ESC.sub(sub, raw[2:-1])
    if raw.startswith(b'"'):
        return _DQ_ESC.sub(rb"\1", raw[1:-1])
    return raw


def _text(raw: bytes) -> str:
    return raw.decode("utf-8", "replace")


@lru_cache(maxsize=65536)
def _parse_one(line: bytes):
    """Parse a single declaration into (name, value), or None if it is not one.

    value is a str for scalars, a tuple of (key, value) pairs for arrays, and None for
    a variable that is declared but has no value.
    """
    match = _DECL.fullmatch(line)
    if not match:
        return None
    name, raw, flags = _text(match["name"]), match["value"], match["flags"]
    if raw is None:
        return name, None
    if (b"a" in flags or b"A" in flags) and raw.startswith(b"("):
        return name, tuple((_text(_unquote(k)), _text(_unquote(v))) for k, v in _ITEM.findall(raw))
    return name, _text(_unquote(raw))


def parse(dump: bytes) -> dict:
    """Return {name: value} for a whole `declare -p` dump."""
    result = {}
    lines = dump.splitlines(keepends=True) if b"\r" not in dump else re.findall(rb"[^\n]*\n", dump)
    for line in lines:
        item = _parse_one(line)
        if item is None:
            break
        result[item[0]] = item[1]
    else:
        return result
    # Slow path: older Bash 5 releases print newlines in values literally.
    return {item[0]: item[1] for item in (_parse_one(m.group(0)) for m in _DECL.finditer(dump)) if item is not None}
