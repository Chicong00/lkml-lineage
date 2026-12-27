"""What an object is made of, so that two versions of it can be compared (docs/designs/diff.md).

Each parameter becomes a fingerprint, together with where it was written and whether it can change
a value. Spaces and SQL comments are left out of the fingerprint.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Collection, Iterable, Iterator
from dataclasses import dataclass
from enum import Enum
from typing import Any

from lkml_graph import looker_rules as rules
from lkml_graph.references import without_comments
from lkml_graph.resolve import (
    Origin,
    Resolved,
    ResolvedBlock,
    ResolvedList,
    ResolvedObject,
    ResolvedParam,
)


class Effect(Enum):
    VALUE = "value"  # can change numbers or rows
    STRUCTURE = "structure"  # what the object is built from, but its effect is seen elsewhere
    NONE = "none"  # only matters when it names something else


@dataclass(frozen=True)
class Part:
    """One parameter. ``own`` is False when all of it is inherited, ``mixed`` when some of it is."""

    digest: str
    effect: Effect
    own: bool
    mixed: bool
    origin: Origin


Definition = dict[str, Part]


def define(
    items: Iterable[Resolved], owner: str, values: Collection[str] | None = None
) -> Definition:
    """``items`` are the parameters of one object, and ``owner`` the view or explore it is in.

    ``values`` are the parameters that can change a value, when only a few can.
    """
    groups: dict[str, list[Resolved]] = {}
    effects: dict[str, Effect] = {}
    for key, effect, item in _parts(items):
        groups.setdefault(key, []).append(item)
        effects[key] = effect
        if values is not None:
            effects[key] = Effect.VALUE if key in values else Effect.NONE
    return {key: _part(found, effects[key], owner) for key, found in groups.items()}


def define_object(target: ResolvedObject) -> Definition:
    """A view, explore or dashboard without the objects in it, which are compared themselves."""
    if target.kind == "dashboard":
        result = define((), target.name)
    else:
        members = {"set", "test"} | rules.FIELD_KINDS if target.kind == "view" else {"join"}
        result = define((i for i in target.items if i.key not in members), target.name)
    parents = (*target.parents, *target.missing)
    if parents:
        names = [parent.name for parent in parents]
        origin = parents[-1].origin
        result["extends"] = Part(_digest(names), Effect.STRUCTURE, True, False, origin)
    return result


def _parts(items: Iterable[Resolved]) -> Iterator[tuple[str, Effect, Resolved]]:
    for item in items:
        if item.key == "derived_table" and isinstance(item, ResolvedBlock):
            yield from _derived_table(item)
        else:
            yield item.key, _effect(item.key), item


def _derived_table(block: ResolvedBlock) -> Iterator[tuple[str, Effect, Resolved]]:
    for item in block.items:
        if item.key == "explore_source" and isinstance(item, ResolvedBlock):
            rest = []
            for part in item.items:
                if part.key == "column":  # seen in the fields that read it
                    yield "column", Effect.STRUCTURE, part
                elif part.key == "derived_column" and isinstance(part, ResolvedBlock):
                    yield f"derived_column {part.name}", Effect.VALUE, part
                else:
                    rest.append(part)
            source = ResolvedBlock(item.key, item.name, tuple(rest), item.origins)
            yield "explore_source", Effect.VALUE, source
        else:
            effect = Effect.VALUE if item.key in rules.DERIVED_TABLE_CONTENT else Effect.NONE
            yield item.key, effect, item


def _effect(key: str) -> Effect:
    return Effect.NONE if key in rules.WITHOUT_EFFECT_ON_VALUES else Effect.VALUE


def _part(items: list[Resolved], effect: Effect, owner: str) -> Part:
    origins = [origin for item in items for origin in _origins(item)]
    own = [origin for origin in origins if origin.owner == owner]
    mixed = bool(own) and len(own) < len(origins)
    digest = _digest([_plain(item) for item in items])
    return Part(digest, effect, bool(own), mixed, (own or origins)[0])


def _origins(item: Resolved) -> Iterator[Origin]:
    if isinstance(item, ResolvedBlock) and item.items:
        for child in item.items:
            yield from _origins(child)
    else:
        yield from item.origins


def _plain(item: Resolved) -> Any:
    if isinstance(item, ResolvedParam):
        is_sql = item.key.startswith("sql")
        return [item.key, without_comments(item.value) if is_sql else " ".join(item.value.split())]
    if isinstance(item, ResolvedList):
        pairs = [_plain(pair) for pair in item.pairs]
        # The order of filters does not matter
        return [item.key, item.values, sorted(pairs) if item.key == "filters" else pairs]
    # Parameters can be written in any order, but conditions of a "case" cannot
    return [item.key, item.name, sorted((_plain(i) for i in item.items), key=lambda p: str(p[0]))]


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value).encode()).hexdigest()[:16]
