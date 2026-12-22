"""Replace values inside JSON files without re-serializing them.

Only the bytes of each replaced value change. Indentation, key order, line endings, BOM and
every other value stay as they were. New strings are escaped in the style the file already
uses, so an unchanged value would be written back byte for byte.
"""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, replace

JsonPath = tuple[str | int, ...]
Scalar = str | bool | int | float | None

BOM = b"\xef\xbb\xbf"
WHITESPACE = " \t\r\n"
_ESCAPE = re.compile(r"\\(?:u([0-9a-fA-F]{4})|(.))", re.DOTALL)


@dataclass(frozen=True)
class JsonStyle:
    bom: bool = False
    # None: the file has no non-ASCII text, so it does not show whether it would escape it.
    ensure_ascii: bool | None = None
    escape_slash: bool = False
    upper_hex: bool = False


def detect_style(data: bytes) -> JsonStyle:
    bom = data.startswith(BOM)
    text = data[len(BOM):].decode("utf-8") if bom else data.decode("utf-8")
    escapes = [(match.group(1), match.group(2)) for match in _ESCAPE.finditer(text)]
    hex_digits = "".join(code for code, _ in escapes if code)
    raw_non_ascii = any(ord(char) > 0x7F for char in text)
    escaped_non_ascii = any(code and int(code, 16) > 0x7F for code, _ in escapes)
    return JsonStyle(
        bom=bom,
        ensure_ascii=True if escaped_non_ascii else False if raw_non_ascii else None,
        escape_slash=any(char == "/" for _, char in escapes),
        upper_hex=sum(c.isupper() for c in hex_digits) > sum(c.islower() for c in hex_digits),
    )


def encode_scalar(value: Scalar, style: JsonStyle) -> str:
    if isinstance(value, str):
        text = json.dumps(value, ensure_ascii=style.ensure_ascii is not False)
        if style.escape_slash:
            text = text.replace("/", "\\/")
        if style.upper_hex:
            text = re.sub(r"(\\\\)|\\u([0-9a-f]{4})", lambda m: m.group(1) or "\\u" + m.group(2).upper(), text)
        return text
    if value is None or isinstance(value, (bool, int, float)):
        return json.dumps(value, allow_nan=False)
    raise TypeError("Só é possível substituir textos, números, booleanos ou null.")


class _Scanner:
    """Record the text span of each value whose path was requested."""

    def __init__(self, text: str, wanted: set[JsonPath]):
        self.text = text
        self.wanted = wanted
        self.prefixes = {path[:depth] for path in wanted for depth in range(len(path) + 1)}
        self.spans: dict[JsonPath, list[tuple[int, int]]] = {path: [] for path in wanted}

    def skip(self, index: int) -> int:
        while index < len(self.text) and self.text[index] in WHITESPACE:
            index += 1
        return index

    def string_end(self, index: int) -> int:
        index += 1
        while self.text[index] != '"':
            index += 2 if self.text[index] == "\\" else 1
        return index + 1

    def value(self, index: int, path: JsonPath) -> int:
        start = index
        char = self.text[index]
        if char == "{":
            index = self.members(index, path)
        elif char == "[":
            index = self.items(index, path)
        elif char == '"':
            index = self.string_end(index)
        else:
            while index < len(self.text) and self.text[index] not in WHITESPACE + ",]}":
                index += 1
        if path in self.wanted:
            self.spans[path].append((start, index))
        return index

    def members(self, index: int, path: JsonPath) -> int:
        index = self.skip(index + 1)
        if self.text[index] == "}":
            return index + 1
        while True:
            key_end = self.string_end(index)
            key = json.loads(self.text[index:key_end])
            index = self.skip(self.skip(key_end) + 1)
            child = (*path, key) if path is not None else None
            index = self.value(index, child if child in self.prefixes else None)
            index = self.skip(index)
            if self.text[index] == "}":
                return index + 1
            index = self.skip(index + 1)

    def items(self, index: int, path: JsonPath) -> int:
        index = self.skip(index + 1)
        if self.text[index] == "]":
            return index + 1
        position = 0
        while True:
            child = (*path, position) if path is not None else None
            index = self.value(index, child if child in self.prefixes else None)
            index = self.skip(index)
            if self.text[index] == "]":
                return index + 1
            index = self.skip(index + 1)
            position += 1


def _lookup(data, path: JsonPath):
    for step in path:
        if isinstance(data, dict) and isinstance(step, str) and step in data or isinstance(data, list) and type(step) is int and 0 <= step < len(data):
            data = data[step]
        else:
            raise KeyError(f"Caminho ausente no JSON: {list(path)}.")
    return data


def _assign(data, path: JsonPath, value: Scalar) -> None:
    _lookup(data, path[:-1])[path[-1]] = value


def _same(old, new) -> bool:
    return type(old) is type(new) and old == new


def patch_json(data: bytes, changes: Mapping[JsonPath, Scalar], *, prefer_ascii: bool = True) -> bytes:
    """Return ``data`` with each path set to its new scalar value and nothing else changed.

    ``prefer_ascii`` decides how to write accents in a file that has none yet. Pass the style of
    a related file from the same installation to stay consistent with it.
    """
    style = detect_style(data)
    if style.ensure_ascii is None:
        style = replace(style, ensure_ascii=prefer_ascii)
    text = data[len(BOM):].decode("utf-8") if style.bom else data.decode("utf-8")
    expected = json.loads(text)

    pending = {}
    for path, value in changes.items():
        if not path:
            raise KeyError("O caminho precisa apontar para um valor dentro do JSON.")
        current = _lookup(expected, path)
        if isinstance(current, (dict, list)):
            raise TypeError(f"O caminho aponta para um objeto ou lista: {list(path)}.")
        encode_scalar(value, style)
        if not _same(current, value):
            pending[tuple(path)] = value
    if not pending:
        return data

    scanner = _Scanner(text, set(pending))
    scanner.value(scanner.skip(0), ())
    for path, spans in scanner.spans.items():
        if len(spans) != 1:
            raise ValueError(f"Chave repetida no caminho {list(path)}; a substituição seria ambígua.")
    for path, value in pending.items():
        _assign(expected, path, value)

    edits = sorted(((scanner.spans[path][0], value) for path, value in pending.items()), reverse=True)
    for (start, end), value in edits:
        text = text[:start] + encode_scalar(value, style) + text[end:]

    if json.loads(text) != expected:
        raise RuntimeError("A substituição alterou o JSON além dos valores pedidos.")
    return (BOM if style.bom else b"") + text.encode("utf-8")
