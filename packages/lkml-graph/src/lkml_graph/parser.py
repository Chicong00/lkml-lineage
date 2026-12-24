"""Turn one LookML file into blocks and parameters with exact line ranges.

This wraps the ``lkml`` package, which leaves three gaps for us to fill:

* its syntax tree has no line number for closing braces and brackets. Its tokens do, so we
  pair the tokens up ourselves;
* some malformed input makes it loop forever, raise ``IndexError`` or silently ignore the
  rest of the file. Here every such case becomes an ``LKML-E001`` diagnostic;
* it does not accept Windows line endings or a byte order mark.

Nothing in this module raises on bad input.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from lkml import tokens, tree
from lkml.lexer import Lexer
from lkml.parser import Parser

from lkml_graph.model import Diagnostic, Severity


@dataclass(frozen=True)
class Param:
    """``key: value``. String quotes and the closing ``;;`` are not part of the value."""

    key: str
    value: str
    start_line: int
    end_line: int


@dataclass(frozen=True)
class ListParam:
    """``key: [...]``. Holds either plain values or, for ``filters`` and alike, pairs."""

    key: str
    values: tuple[str, ...]
    pairs: tuple[Param, ...]
    start_line: int
    end_line: int


@dataclass(frozen=True)
class Block:
    """``key: name { ... }``. The name keeps its ``+`` when the block is a refinement."""

    key: str
    name: str | None
    items: tuple[Item, ...]
    start_line: int
    end_line: int

    def param(self, key: str) -> Param | None:
        return next((i for i in self.items if isinstance(i, Param) and i.key == key), None)

    def list_param(self, key: str) -> ListParam | None:
        return next((i for i in self.items if isinstance(i, ListParam) and i.key == key), None)

    def blocks(self, key: str) -> tuple[Block, ...]:
        return tuple(i for i in self.items if isinstance(i, Block) and i.key == key)


Item = Block | Param | ListParam


@dataclass(frozen=True)
class ParsedFile:
    """The content of one file. A file that failed to parse has diagnostics and no items."""

    file: str
    items: tuple[Item, ...] = ()
    diagnostics: tuple[Diagnostic, ...] = ()


def parse_file(path: Path, root: Path, name: str | None = None) -> ParsedFile:
    """Parse the file at ``path``, which must be inside the project folder ``root``.

    ``name`` replaces the path relative to ``root`` in the result.
    """
    file = name or path.relative_to(root).as_posix()
    try:
        data = path.read_bytes()
    except OSError as error:
        return _failed(file, 1, f"Cannot read file: {error.strerror}")
    return parse_bytes(data, file)


def parse_bytes(data: bytes, file: str) -> ParsedFile:
    """Parse the content of a file. ``file`` is the name used in diagnostics."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        return _failed(file, error.object[: error.start].count(b"\n") + 1, "File is not UTF-8")
    return parse_text(text, file)


def parse_text(text: str, file: str) -> ParsedFile:
    """Parse LookML source. ``file`` is the project-relative path used in diagnostics."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    try:
        return ParsedFile(file, _parse_items(text))
    except _ParseError as error:
        return _failed(file, error.line, error.message)
    except RecursionError:
        return _failed(file, 1, "Blocks are nested too deeply")


def _failed(file: str, line: int, message: str) -> ParsedFile:
    return ParsedFile(
        file, diagnostics=(Diagnostic("LKML-E001", Severity.ERROR, file, line, message),)
    )


class _ParseError(Exception):
    def __init__(self, line: int, message: str) -> None:
        super().__init__(message)
        self.line = line
        self.message = message


def _parse_items(text: str) -> tuple[Item, ...]:
    if "\0" in text:
        raise _ParseError(text[: text.index("\0")].count("\n") + 1, "File contains a NUL character")
    stream = _SafeLexer(text).scan()
    closing_lines = iter(_closing_lines(stream))
    parser = Parser(stream)
    try:
        document = parser.parse()
    except SyntaxError as error:
        message = str(error)
        line = re.search(r"on line (\d+)", message)
        raise _ParseError(int(line[1]) if line else 1, message) from error
    except KeyError as error:
        raise _duplicate_key_error(parser, str(error.args[0])) from error
    return _convert_items(document.container.items, closing_lines)


class _SafeLexer(Lexer):
    """``lkml``'s lexer, minus the inputs it hangs or crashes on."""

    def peek_multiple(self, length: int) -> str:
        chars = super().peek_multiple(length)
        # scan() asks for two characters only when it is on a ';', and never moves past a single one
        if length == 2 and chars != ";;":
            raise _ParseError(self.line_number, "Unexpected ';' (expected ';;')")
        return chars

    def scan_expression_block(self) -> tokens.ExpressionBlockToken:
        end = self.text.find(";;", self.index)
        if end == -1:
            raise _ParseError(self.line_number, "Expression is never closed with ';;'")
        return tokens.ExpressionBlockToken(self._take(end), self.line_number)

    def scan_quoted_literal(self) -> tokens.QuotedLiteralToken:
        end = self.index
        while (char := self.text[end]) != '"':
            if char == "\0":
                raise _ParseError(self.line_number, "String is missing its closing quote")
            end += 2 if char == "\\" and self.text[end + 1] != "\0" else 1
        chars = self._take(end)
        self.advance()
        return tokens.QuotedLiteralToken(chars, self.line_number)

    def _take(self, end: int) -> str:
        chars = self.text[self.index : end]
        self.index = end
        self.line_number += chars.count("\n")
        return chars


def _closing_lines(stream: Sequence[tokens.Token]) -> list[int]:
    """Closing line of every ``{`` and ``[``, in the order they open."""
    lines: list[int] = []
    still_open: list[tuple[int, tokens.Token]] = []
    for token in stream:
        if isinstance(token, tokens.BlockStartToken | tokens.ListStartToken):
            still_open.append((len(lines), token))
            lines.append(0)
        elif isinstance(token, tokens.BlockEndToken | tokens.ListEndToken):
            opener, bracket = (
                (tokens.BlockStartToken, "}")
                if isinstance(token, tokens.BlockEndToken)
                else (tokens.ListStartToken, "]")
            )
            if not still_open or not isinstance(still_open[-1][1], opener):
                raise _ParseError(token.line_number, f"Unexpected '{bracket}'")
            index, _ = still_open.pop()
            lines[index] = token.line_number
    if still_open:
        _, token = still_open[-1]
        bracket = "{" if isinstance(token, tokens.BlockStartToken) else "["
        raise _ParseError(token.line_number, f"'{bracket}' is never closed")
    return lines


def _duplicate_key_error(parser: Parser, message: str) -> _ParseError:
    """Locate the repeated parameter: the last one with that key in the block just read."""
    match = re.search(r'"(.*?)"', message)
    key = match[1] if match else ""
    depth = 0
    for token in reversed(parser.tokens[: parser.index]):
        if isinstance(token, tokens.BlockEndToken):
            depth += 1
        elif isinstance(token, tokens.BlockStartToken):
            depth -= 1
        elif depth == 0 and isinstance(token, tokens.LiteralToken) and token.value == key:
            return _ParseError(token.line_number, f"'{key}' is set more than once in this block")
    return _ParseError(1, message)


def _convert_items(
    nodes: Sequence[tree.BlockNode | tree.PairNode | tree.ListNode], closing_lines: Iterator[int]
) -> tuple[Item, ...]:
    # Nodes are visited in source order, so each block or list takes the next closing line.
    items: list[Item] = []
    for node in nodes:
        key, start = node.type.value, _line(node.type)
        if isinstance(node, tree.PairNode):
            items.append(_convert_pair(node))
        elif isinstance(node, tree.ListNode):
            end = next(closing_lines)
            pairs = tuple(_convert_pair(i) for i in node.items if isinstance(i, tree.PairNode))
            values = tuple(i.value for i in node.items if isinstance(i, tree.SyntaxToken))
            items.append(ListParam(key, values, pairs, start, end))
        else:
            end = next(closing_lines)
            name = node.name.value if node.name else None
            children = _convert_items(node.container.items, closing_lines)
            items.append(Block(key, name, children, start, end))
    return tuple(items)


def _convert_pair(node: tree.PairNode) -> Param:
    # lkml numbers a value by the line it ends on
    value = node.value.value
    if isinstance(node.value, tree.ExpressionSyntaxToken):
        value = value.strip()
    return Param(node.type.value, value, _line(node.type), _line(node.value))


def _line(token: tree.SyntaxToken) -> int:
    assert token.line_number is not None  # always set on parsed tokens
    return token.line_number
