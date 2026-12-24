"""Find the fields and views named in Liquid code.

Only the forms on Looker's "Liquid variable reference" page are recognised
(https://docs.cloud.google.com/looker/docs/liquid-variable-reference). Any other name is
returned as UNKNOWN, so that it can be reported instead of guessed.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from enum import Enum

_CODE = re.compile(r"\{%-?\s*(?P<tag>\w*)(?P<args>.*?)-?%\}|\{\{-?(?P<output>.*?)-?\}\}", re.DOTALL)
_BRANCHES = {"if", "unless", "case", "for"}
_SKIPPED = {"comment", "raw"}
# {% parameter NAME %}. incrementcondition takes no name.
_NAME_TAGS = {"condition", "date_end", "date_start", "parameter"}
_KEYWORDS = {
    *("and", "or", "not", "contains", "in", "true", "false", "nil", "null", "empty", "blank"),
    *("forloop", "limit", "offset", "reversed"),
}
_OWN_VALUES = {"rendered_value", "filterable_value", "link", "linked_value"}
_FIELD_VARIABLES = {
    *("_value", "_rendered_value", "_filterable_value", "_link", "_linked_value"),
    *("_parameter_value", "_model", "_view", "_explore", "_field", "_query"),
    *("_in_query", "_is_selected", "_is_filtered"),
}
# Documented only with a view name in front of the field
_SCOPED_VARIABLES = {"_is_filtered", "_is_selected"}

_SUBSCRIPT = re.compile(r"([\w.]+)\s*\[\s*\\?(['\"])(.*?)\\?\2\s*\]")
_STRING = re.compile(r"\\?\"[^\"]*\"|'[^']*'")
_FILTER_OR_ARGUMENT_NAME = re.compile(r"\|\s*\w+|\b\w+\s*:")
_PATH = re.compile(r"(?<![\w.])[A-Za-z_]\w*(?:\.\w+)*")
_LOCAL = re.compile(r"\s*(\w+)")


class Form(Enum):
    LOOKML = "lookml"  # ${field}, or a parameter that names a field
    FIELD = "field"  # field._value, view.field._value
    IN_QUERY = "in_query"  # view.field._in_query
    VIEW = "view"  # view._in_query
    VALUE = "value"  # value: also the field called "value", if the view has one
    UNKNOWN = "unknown"


@dataclass
class Scan:
    names: list[tuple[int, str, Form]] = field(default_factory=list)
    code: list[tuple[int, int]] = field(default_factory=list)
    branches: list[tuple[int, int]] = field(default_factory=list)  # only used on a condition
    skipped: list[tuple[int, int]] = field(default_factory=list)  # comment and raw blocks


def scan(text: str) -> Scan:
    result = Scan()
    if "{%" not in text and "{{" not in text:
        return result
    local: set[str] = set()
    skipping: tuple[str, int] | None = None
    open_branches: list[int] = []
    for match in _CODE.finditer(text):
        tag, args, start = match["tag"] or "", match["args"] or "", match.start()
        result.code.append(match.span())
        if skipping:
            if tag == f"end{skipping[0]}":
                result.skipped.append((skipping[1], match.end()))
                skipping = None
            continue
        if tag in _SKIPPED:
            skipping = (tag, start)
            continue
        if tag in _BRANCHES:
            open_branches.append(start)
        elif tag.removeprefix("end") in _BRANCHES and open_branches:
            result.branches.append((open_branches.pop(), match.end()))
        if tag in ("assign", "capture", "for"):
            variable = _LOCAL.match(args)
            local |= {variable[1]} if variable else set()
        if tag in _NAME_TAGS:
            name = args.strip()
            known = re.fullmatch(r"\w+(\.\w+)?", name)
            result.names.append((start, name, Form.FIELD if known else Form.UNKNOWN))
        else:
            expression = match["output"] if match["output"] is not None else args
            result.names += ((start, *found) for found in _in_expression(expression, local))
    if skipping:
        result.skipped.append((skipping[1], len(text)))
    result.branches += ((start, len(text)) for start in open_branches)
    return result


def _in_expression(expression: str, local: set[str]) -> Iterator[tuple[str, Form]]:
    for match in _SUBSCRIPT.finditer(expression):
        variable, key = match[1], match[3]
        if variable in ("_filters", "row"):
            yield key, Form.FIELD if re.fullmatch(r"\w+\.\w+", key) else Form.UNKNOWN
        elif variable not in ("_user_attributes", "_localization") and variable not in local:
            yield match[0], Form.UNKNOWN
    expression = _STRING.sub(" ", _SUBSCRIPT.sub(" ", expression))
    for match in _PATH.finditer(_FILTER_OR_ARGUMENT_NAME.sub(" ", expression)):
        path = match[0]
        parts = path.split(".")
        if parts[0] in local | _KEYWORDS | _OWN_VALUES or parts[0].startswith("_"):
            continue  # _model._name and the like describe the field that uses them
        yield _classify(path, parts)


def _classify(path: str, parts: list[str]) -> tuple[str, Form]:
    if path == "value":
        return path, Form.VALUE
    size = next((i for i, part in enumerate(parts) if part.startswith("_")), len(parts))
    variable = parts[size] if size < len(parts) else ""
    if variable in _FIELD_VARIABLES:
        name = ".".join(parts[:size])
        if size == 1 and variable == "_in_query":
            return name, Form.VIEW
        if size == 2 and variable == "_in_query":
            return name, Form.IN_QUERY
        if size == 2 or (size == 1 and variable not in _SCOPED_VARIABLES):
            return name, Form.FIELD
    return path, Form.UNKNOWN
