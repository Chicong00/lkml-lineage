"""Find the references written in LookML parameters. Finding what they mean is graph.py's job."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

from lkml_graph.fields import param
from lkml_graph.liquid import Form, scan
from lkml_graph.resolve import Origin, Resolved, ResolvedBlock, ResolvedList, ResolvedParam

# Parameters whose value is the name of a field, as "field" or "view.field"
_FIELD_NAME_PARAMS = {"label_from_parameter", "list_field", "order_by_field", "suggest_dimension"}
_FIELD_NAME_LISTS = {"required_fields"}

_REFERENCE = re.compile(r"\$\{([^{}]*)\}")
# Strings come first, so that "--" inside one is not taken for a comment
_STRING_OR_COMMENT = re.compile(
    r"'(?:[^']|'')*'|\"[^\"]*\"|(?P<comment>--[^\n]*|/\*.*?\*/)", re.DOTALL
)
_IGNORED = {"TABLE", "EXTENDED"}


# Parameters of a field that accept Liquid, besides those that start with "sql"
_LIQUID_PARAMS = {"description", "group_item_label", "group_label", "html", "label", "view_label"}
_LIQUID_BLOCKS = {"action", "link"}


@dataclass(frozen=True)
class Reference:
    """``text`` is ``field``, ``view.field``, ``view.SQL_TABLE_NAME`` or, for ``Form.VIEW``, a view.

    ``via`` is the parameter it is written in. ``conditional`` is a ``${}`` in a Liquid branch.
    """

    text: str
    via: str
    origin: Origin
    form: Form = Form.LOOKML
    in_sql_comment: bool = False
    conditional: bool = False

    @property
    def kind(self) -> str:
        hard = self.form is Form.LOOKML and not self.conditional
        return "references" if hard else "conditional_ref"


def find_references(items: tuple[Resolved, ...], *, in_field: bool = False) -> Iterator[Reference]:
    """References in the parameters of a field, join, explore or derived table."""
    for item in items:
        origin = item.origins[-1]
        if isinstance(item, ResolvedBlock):
            if in_field and item.key in _LIQUID_BLOCKS:
                yield from _in_liquid_block(item, item.key)
            else:
                yield from _in_block(item)
        elif isinstance(item, ResolvedList):
            if item.key == "filters":
                for pair in item.pairs:
                    yield Reference(pair.key, "filters", pair.origins[-1])
            elif item.key in _FIELD_NAME_LISTS:
                for value in item.values:
                    yield Reference(value, item.key, origin)
        elif item.key in _FIELD_NAME_PARAMS:
            yield Reference(item.value, item.key, origin)
        elif item.key.startswith("sql"):
            yield from find_in_sql(item)
        elif in_field and item.key in _LIQUID_PARAMS:
            yield from _in_text(item, item.key)


def _in_block(block: ResolvedBlock) -> Iterator[Reference]:
    # Joins are not here, because they are nodes of their own
    if block.key in ("access_filter", "filters"):  # filters: { field: x value: "1" } is older
        field = param(block.items, "field")
        if field:
            yield Reference(field, block.key, block.origins[-1])
    elif block.key in ("always_filter", "conditionally_filter"):
        for found in find_references(block.items):
            yield Reference(found.text, block.key, found.origin)
    elif block.key in ("case", "when"):
        yield from find_references(block.items)


def _in_liquid_block(block: ResolvedBlock, via: str) -> Iterator[Reference]:
    for item in block.items:
        if isinstance(item, ResolvedBlock):
            yield from _in_liquid_block(item, via)
        elif isinstance(item, ResolvedParam):
            yield from _in_text(item, via)


def _in_text(item: ResolvedParam, via: str) -> Iterator[Reference]:
    for _, name, form in scan(item.value).names:
        yield Reference(name, via, item.origins[-1], form)


def find_in_sql(item: ResolvedParam) -> Iterator[Reference]:
    text, liquid, origin = item.value, scan(item.value), item.origins[-1]
    # Quotes and dashes inside Liquid code are not SQL
    sql = text
    for start, end in liquid.code:
        sql = sql[:start] + " " * (end - start) + sql[end:]
    comments = [m.span() for m in _STRING_OR_COMMENT.finditer(sql) if m["comment"] is not None]
    for start, name, form in liquid.names:
        yield Reference(name, item.key, origin, form, _inside(start, comments))
    for match in _REFERENCE.finditer(text):
        # ${field::type} only casts the value
        name = match[1].partition("::")[0].strip()
        if name not in _IGNORED:
            commented = _inside(match.start(), comments + liquid.skipped)
            conditional = _inside(match.start(), liquid.branches)
            yield Reference(name, item.key, origin, Form.LOOKML, commented, conditional)


def _inside(position: int, spans: list[tuple[int, int]]) -> bool:
    return any(start <= position < end for start, end in spans)
