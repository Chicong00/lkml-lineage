"""Find the references written in LookML parameters. Finding what they mean is graph.py's job."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

from lkml_lineage import looker_rules as rules
from lkml_lineage.fields import param
from lkml_lineage.liquid import Form, Scan, scan
from lkml_lineage.resolve import Origin, Resolved, ResolvedBlock, ResolvedList, ResolvedParam

_REFERENCE = re.compile(r"\$\{([^{}]*)\}")
# Strings come first, so that "--" inside one is not taken for a comment
_STRING_OR_COMMENT = re.compile(
    r"'(?:[^']|'')*'|\"[^\"]*\"|(?P<comment>--[^\n]*|/\*.*?\*/)", re.DOTALL
)
_STRING_OR_LINE_COMMENT = re.compile(r"'(?:[^']|'')*'|\"[^\"]*\"|(?P<comment>--[^\n]*)")
# ${TABLE}.column, where the column can be quoted
_COLUMN = re.compile(r"\$\{TABLE\}\s*\.\s*[\"`\[]?(\w+)")
_FIELD = re.compile(r"\w+\.\w+")
# A name on its own: not a function, and not a part of another name
_WORD = re.compile(r"(?<![\w.$])[A-Za-z_]\w*(?![\w.])(?!\s*\()")


@dataclass(frozen=True)
class Reference:
    """``text`` is ``field``, ``view.field``, ``view.SQL_TABLE_NAME`` or, for ``Form.VIEW``, a view.
    For ``Form.SET`` it ends with the ``*``.

    ``via`` is the parameter it is written in. ``conditional`` is a ``${}`` in a Liquid branch.
    """

    text: str
    via: str
    origin: Origin
    form: Form = Form.LOOKML
    in_sql_comment: bool = False
    conditional: bool = False
    excluded: bool = False

    @property
    def is_liquid(self) -> bool:
        return self.form not in (Form.LOOKML, Form.SET, Form.WHOLE_VIEW)

    @property
    def kind(self) -> str:
        hard = not self.is_liquid and not self.conditional
        return "references" if hard else "conditional_ref"


def find_references(items: tuple[Resolved, ...], *, in_field: bool = False) -> Iterator[Reference]:
    """References in the parameters of a field, join, explore or derived table."""
    for item in items:
        origin = item.origins[-1]
        if isinstance(item, ResolvedBlock):
            if in_field and item.key in rules.LIQUID_BLOCKS:
                yield from _in_liquid_block(item, item.key)
            else:
                yield from _in_block(item)
        elif isinstance(item, ResolvedList):
            yield from _in_list(item)
        elif item.key in rules.FIELD_NAME_PARAMS:
            yield Reference(item.value, item.key, origin)
        elif item.key.startswith("sql"):
            yield from find_in_sql(item)
        elif in_field and item.key in rules.LIQUID_PARAMS:
            yield from _in_text(item, item.key)


def _in_list(item: ResolvedList) -> Iterator[Reference]:
    origin = item.origins[-1]
    if item.key == "filters":
        for pair in item.pairs:
            yield Reference(pair.key, "filters", pair.origins[-1])
    elif item.key in rules.FIELD_NAME_LISTS:
        for value in item.values:
            yield Reference(value, item.key, origin)
    elif item.key in rules.FIELD_OR_SET_LISTS:
        for value in item.values:
            name = value.removeprefix("-")
            form = Form.SET if name.endswith("*") else Form.LOOKML
            yield Reference(name, item.key, origin, form, excluded=name != value)


def _in_block(block: ResolvedBlock) -> Iterator[Reference]:
    # Joins are not here, because they are nodes of their own
    if block.key in rules.FIELD_BLOCKS:
        field = param(block.items, "field")
        if field:
            yield Reference(field, block.key, block.origins[-1])
    elif block.key in rules.EXPLORE_FILTER_BLOCKS:
        for found in find_references(block.items):
            yield Reference(found.text, block.key, found.origin)
    elif block.key in rules.QUERY_BLOCKS:
        yield from _in_query(block, block.key)
    elif block.key in rules.SQL_BLOCKS:
        yield from find_references(block.items)


def _in_query(block: ResolvedBlock, via: str) -> Iterator[Reference]:
    """The fields of an aggregate table or a query of an explore."""
    for item in block.items:
        origin = item.origins[-1]
        if isinstance(item, ResolvedBlock):  # "query" and "materialization"
            yield from _in_query(item, via)
        elif isinstance(item, ResolvedParam):
            if item.key == rules.INCREMENT_KEY:
                yield Reference(item.value, via, origin)
        elif item.key in rules.QUERY_FIELD_LISTS:
            yield from (Reference(value, via, origin) for value in item.values)
        elif item.key in ("filters", "sorts"):
            yield from (Reference(pair.key, via, pair.origins[-1]) for pair in item.pairs)


def find_in_explore_source(source: ResolvedBlock) -> Iterator[Reference]:
    """References of a native derived table to fields of its explore."""
    for item in source.items:
        origin = item.origins[-1]
        if isinstance(item, ResolvedBlock):
            if item.key == "column":
                field = param(item.items, "field") or f"{source.name}.{item.name}"
                yield Reference(field, item.key, origin)
            elif item.key in ("bind_filters", "filters"):
                name = param(item.items, "to_field" if item.key == "bind_filters" else "field")
                if name:
                    yield Reference(name, item.key, origin)
        elif isinstance(item, ResolvedList):
            for pair in item.pairs:  # filters, dev_filters and sorts
                yield Reference(pair.key, item.key, pair.origins[-1])
        elif item.key == "expression_custom_filter":
            yield from find_in_sql(item)


def _in_liquid_block(block: ResolvedBlock, via: str) -> Iterator[Reference]:
    for item in block.items:
        if isinstance(item, ResolvedBlock):
            yield from _in_liquid_block(item, via)
        elif isinstance(item, ResolvedParam):
            yield from _in_text(item, via)


def _in_text(item: ResolvedParam, via: str) -> Iterator[Reference]:
    for _, name, form in scan(item.value).names:
        yield Reference(name, via, item.origins[-1], form)


def find_columns(items: tuple[Resolved, ...]) -> Iterator[Reference]:
    """Columns that a field reads with ``${TABLE}.column``. ``text`` is the column."""
    for item in items:
        if isinstance(item, ResolvedBlock) and item.key in rules.SQL_BLOCKS:
            yield from find_columns(item.items)
        elif isinstance(item, ResolvedParam) and item.key.startswith("sql"):
            liquid = scan(item.value)
            hidden = _comments(_without_liquid(item.value, liquid)) + liquid.skipped
            for match in _COLUMN.finditer(item.value):
                if not _inside(match.start(), hidden):
                    conditional = _inside(match.start(), liquid.branches)
                    origin = item.origins[-1]
                    yield Reference(match[1], "column", origin, conditional=conditional)


def find_words(item: ResolvedParam) -> set[str]:
    """The names in SQL that are not functions, strings or comments."""
    sql = _without_liquid(item.value, scan(item.value))
    return set(_WORD.findall(_without_strings_and_comments(sql)))


def _without_liquid(sql: str, liquid: Scan) -> str:
    # Quotes and dashes inside Liquid code are not SQL
    for start, end in liquid.code:
        sql = sql[:start] + " " * (end - start) + sql[end:]
    return sql


def _without_strings_and_comments(sql: str) -> str:
    parts, end = [], 0
    for match in _strings_and_comments(sql):
        parts.append(sql[end : match.start()])
        end = match.end()
    return " ".join([*parts, sql[end:]])


def without_comments(text: str) -> str:
    """SQL without comments and extra spaces, to compare two versions of it."""
    if "\\'" in text or '\\"' in text:
        # Databases disagree on where such a string ends, so a comment cannot be told apart
        return " ".join(text.split())
    parts, end = [], 0
    for start, stop in _comments(_without_liquid(text, scan(text))):
        parts.append(text[end:start])
        end = stop
    return " ".join(" ".join([*parts, text[end:]]).split())


def _comments(sql: str) -> list[tuple[int, int]]:
    return [m.span() for m in _strings_and_comments(sql) if m["comment"] is not None]


def _strings_and_comments(sql: str) -> Iterator[re.Match[str]]:
    """The same as ``_STRING_OR_COMMENT.finditer``, but fast when a "/*" is never closed."""
    # With an end added, every "/*" closes. One that needs it was never closed, and no later one is
    pattern, text, at = _STRING_OR_COMMENT, sql + "\n*/", 0
    while match := pattern.search(text, at):
        if match.end() > len(sql):
            pattern, text, at = _STRING_OR_LINE_COMMENT, sql, match.start() + 1
            continue
        yield match
        at = match.end()


def find_in_sql(item: ResolvedParam) -> Iterator[Reference]:
    text, liquid, origin = item.value, scan(item.value), item.origins[-1]
    comments = _comments(_without_liquid(text, liquid))
    for start, name, form in liquid.names:
        yield Reference(name, item.key, origin, form, _inside(start, comments))
    for match in _REFERENCE.finditer(text):
        # ${field::type} only casts the value
        name = match[1].partition("::")[0].strip()
        if name not in (rules.TABLE, rules.EXTENDED):
            commented = _inside(match.start(), comments + liquid.skipped)
            conditional = _inside(match.start(), liquid.branches)
            yield Reference(name, item.key, origin, Form.LOOKML, commented, conditional)


def _inside(position: int, spans: list[tuple[int, int]]) -> bool:
    return any(start <= position < end for start, end in spans)


# --- dashboards ---


def find_in_tile(items: tuple[Resolved, ...], via: str = "") -> Iterator[Reference]:
    """The fields that a tile, or one of its merged queries, names. ``via`` is what it is in."""
    for item in items:
        origin, name = item.origins[-1], via or item.key
        if item.key in rules.TILE_FIELD_LISTS:
            yield from (Reference(value, name, origin) for value in _texts(item))
        elif item.key == "sorts":  # "view.field desc 0"
            words = [value.split() for value in _texts(item)]
            yield from (Reference(found[0], name, origin) for found in words if found)
        elif item.key == "filters":
            yield from (Reference(p.key, name, p.origins[-1]) for p in pairs(item))
        elif item.key == "listen":  # the name of the dashboard filter is before the field
            yield from (Reference(p.value, name, p.origins[-1]) for p in pairs(item))
        elif item.key in rules.TILE_EXPRESSIONS and isinstance(item, ResolvedParam):
            for match in _REFERENCE.finditer(item.value):
                text = match[1].strip()
                for ending in rules.TOTALS:
                    text = text.removesuffix(ending)
                yield Reference(text, name, origin)
        elif item.key == rules.DYNAMIC_FIELDS and isinstance(item, ResolvedBlock):
            for field in item.items:
                if isinstance(field, ResolvedBlock):
                    yield from _in_dynamic_field(field, name)


def _in_dynamic_field(field: ResolvedBlock, via: str) -> Iterator[Reference]:
    yield from find_in_tile(field.items, via)
    for item in field.items:
        if item.key == "based_on" and isinstance(item, ResolvedParam) and item.value:
            yield Reference(item.value, via, item.origins[-1])
        elif item.key == "args":
            # The others are labels and sizes of the groups
            entries = item.items if isinstance(item, ResolvedBlock) else (item,)
            for entry in entries:
                for value in () if isinstance(entry, ResolvedBlock) else _texts(entry):
                    if _FIELD.fullmatch(value):
                        yield Reference(value, via, entry.origins[-1])


def dynamic_names(items: tuple[Resolved, ...]) -> set[str]:
    """The names of the custom fields and table calculations of a tile."""
    return {
        name.value
        for item in items
        if item.key == rules.DYNAMIC_FIELDS and isinstance(item, ResolvedBlock)
        for field in item.items
        if isinstance(field, ResolvedBlock)
        for name in field.items
        if name.key in rules.DYNAMIC_FIELD_KINDS and isinstance(name, ResolvedParam)
    }


def pairs(item: Resolved) -> Iterator[ResolvedParam]:
    """The ``name: value`` lines of a block in a dashboard."""
    for entry in item.items if isinstance(item, ResolvedBlock) else ():
        if isinstance(entry, ResolvedParam):
            yield entry
        elif isinstance(entry, ResolvedList):  # a value that is a list
            yield ResolvedParam(entry.key, "", entry.origins)


def _texts(item: Resolved) -> tuple[str, ...]:
    if isinstance(item, ResolvedParam):
        return (item.value,) if item.value else ()
    return item.values if isinstance(item, ResolvedList) else ()
