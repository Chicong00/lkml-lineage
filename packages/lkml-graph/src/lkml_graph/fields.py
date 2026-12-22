"""Names inside views and explores: which fields exist, and what an explore calls each view.

The rules, and the Looker pages they come from, are in docs/specs/02 sections 5 and 7.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from lkml_graph.resolve import (
    FIELD_KEYS,
    Resolved,
    ResolvedBlock,
    ResolvedList,
    ResolvedModel,
    ResolvedObject,
    ResolvedParam,
)

# Used when a time group has no timeframes. Confirmed in Looker.
DEFAULT_TIMEFRAMES = (
    *("date", "day_of_month", "day_of_week", "day_of_week_index", "day_of_year"),
    *("hour", "hour_of_day", "minute", "month", "month_name", "month_num"),
    *("quarter", "quarter_of_year", "time", "time_of_day", "week", "week_of_year", "year"),
)
ALL_INTERVALS = ("second", "minute", "hour", "day", "week", "month", "quarter", "year")

_ALL_FIELDS = "ALL_FIELDS*"


def param(items: tuple[Resolved, ...], key: str) -> str | None:
    for item in items:
        if isinstance(item, ResolvedParam) and item.key == key:
            return item.value
    return None


def blocks(items: tuple[Resolved, ...], key: str) -> list[ResolvedBlock]:
    return [i for i in items if isinstance(i, ResolvedBlock) and i.key == key]


def values(items: tuple[Resolved, ...], key: str) -> tuple[str, ...]:
    for item in items:
        if isinstance(item, ResolvedList) and item.key == key:
            return item.values
    return ()


@dataclass(frozen=True)
class GeneratedField:
    name: str
    group: str
    part: str  # the timeframe or interval


class ViewFields:
    """The fields of one view, by the name used in references."""

    def __init__(self, view: ResolvedObject) -> None:
        self.view = view
        self.written: dict[str, ResolvedBlock] = {}
        self.groups: dict[str, ResolvedBlock] = {}
        self.generated: dict[str, GeneratedField] = {}
        self.sets = {b.name: values(b.items, "fields") for b in blocks(view.items, "set")}
        for block in view.items:
            if isinstance(block, ResolvedBlock) and block.key in FIELD_KEYS and block.name:
                target = self.groups if block.key == "dimension_group" else self.written
                target.setdefault(block.name, block)
        self.clashes: list[GeneratedField] = []
        for group in self.groups.values():
            for field in _generate(group):
                if field.name in self.written or field.name in self.generated:
                    self.clashes.append(field)
                else:
                    self.generated[field.name] = field

    def key_of(self, name: str) -> str | None:
        """The kind of the field called ``name``, or None when there is none."""
        if name in self.written:
            return self.written[name].key
        return "dimension" if name in self.generated else None

    def is_unclear(self, name: str) -> bool:
        """Whether Looker's documentation leaves open if ``name`` exists."""
        for group_name, group in self.groups.items():
            kind = param(group.items, "type")
            if kind == "time":
                if name == f"{group_name}_raw" and not values(group.items, "timeframes"):
                    return True
            elif kind != "duration" and (
                name.startswith(f"{group_name}_") or name.endswith(f"_{group_name}")
            ):
                return True
        return False

    def names_from(self, block: ResolvedBlock) -> set[str]:
        """Names under which a written field appears in an explore."""
        if block.key != "dimension_group":
            return {block.name or ""}
        return {f.name for f in self.generated.values() if f.group == block.name}

    def primary_key(self) -> str | None:
        for name, block in self.written.items():
            if block.key == "dimension" and param(block.items, "primary_key") == "yes":
                return name
        return None


def _generate(group: ResolvedBlock) -> Iterator[GeneratedField]:
    name, kind = group.name or "", param(group.items, "type")
    if kind == "time":
        for part in values(group.items, "timeframes") or DEFAULT_TIMEFRAMES:
            yield GeneratedField(name if part == "yesno" else f"{name}_{part}", name, part)
    elif kind == "duration":
        for part in values(group.items, "intervals") or ALL_INTERVALS:
            yield GeneratedField(f"{part}s_{name}", name, part)


class ExploreNames:
    """What an explore calls its views, and which fields it leaves out."""

    def __init__(self, explore: ResolvedObject, views: dict[str, ViewFields]) -> None:
        self.explore = explore
        self.views = views
        view_name = param(explore.items, "view_name")
        self.base = view_name or explore.name
        self.view_of = {self.base: param(explore.items, "from") or self.base}
        self.joins = {b.name: b for b in blocks(explore.items, "join") if b.name}
        for name, join in self.joins.items():
            self.view_of.setdefault(name, param(join.items, "from") or name)

    def includes(self, alias: str, names: set[str]) -> bool:
        """Whether any of these fields of view ``alias`` can be used in the explore."""
        fields = values(self.explore.items, "fields")
        join = self.joins.get(alias) if alias != self.base else None
        join_fields = values(join.items, "fields") if join else ()
        return any(
            self._selects(fields, alias, name, self.base)
            and self._selects(join_fields, alias, name, alias)
            for name in names
        )

    def _selects(self, entries: tuple[str, ...], alias: str, name: str, scope: str) -> bool:
        # A list that only removes fields starts from all of them
        selected = all(entry.startswith("-") for entry in entries)
        for entry in entries:
            if self._matches(entry.removeprefix("-"), alias, name, scope, frozenset()):
                selected = not entry.startswith("-")
        return selected

    def _matches(self, entry: str, alias: str, name: str, scope: str, seen: frozenset[str]) -> bool:
        if entry == _ALL_FIELDS:
            return True
        view, dot, member = entry.rpartition(".")
        view = view if dot else scope
        if view != alias:
            return False
        if not member.endswith("*"):
            return member == name
        if member == _ALL_FIELDS:
            return True
        fields = self.views.get(self.view_of.get(alias, ""))
        members = fields.sets.get(member[:-1]) if fields else None
        if members is None or member in seen:
            return False
        chosen = False
        for item in members:
            if self._matches(item.removeprefix("-"), alias, name, alias, seen | {member}):
                chosen = not item.startswith("-")
        return chosen


def explore_names(model: ResolvedModel, views: dict[str, ViewFields]) -> dict[str, ExploreNames]:
    return {name: ExploreNames(explore, views) for name, explore in model.explores.items()}
