"""Find the references written in LookML parameters. Finding what they mean is graph.py's job."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

from lkml_graph.fields import param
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


@dataclass(frozen=True)
class Reference:
    """``text`` is ``field``, ``view.field`` or ``view.SQL_TABLE_NAME``; ``via`` the parameter."""

    text: str
    via: str
    origin: Origin
    in_sql_comment: bool = False


def find_references(items: tuple[Resolved, ...]) -> Iterator[Reference]:
    """References in the parameters of a field, join, explore or derived table."""
    for item in items:
        origin = item.origins[-1]
        if isinstance(item, ResolvedBlock):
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


def find_in_sql(item: ResolvedParam) -> Iterator[Reference]:
    comments = [
        m.span() for m in _STRING_OR_COMMENT.finditer(item.value) if m["comment"] is not None
    ]
    for match in _REFERENCE.finditer(item.value):
        # ${field::type} only casts the value
        text = match[1].partition("::")[0].strip()
        if text not in _IGNORED:
            commented = any(start <= match.start() < end for start, end in comments)
            yield Reference(text, item.key, item.origins[-1], commented)
