"""Apply ``extends`` and refinements: the final views and explores of one model.

The rules, and the Looker pages they come from, are in docs/reference/lookml-rules.md,
"extends and refinements". Every value remembers which definitions it was written in, so later steps
can link to the code and compare versions.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace

from lkml_lineage import looker_rules as rules
from lkml_lineage.model import Diagnostic, Severity
from lkml_lineage.parser import Block, Item, ListParam, Param
from lkml_lineage.project import Model, Project


@dataclass(frozen=True)
class Origin:
    """A place in the code that contributed to a value. ``owner`` is the view or explore."""

    owner: str
    file: str
    start_line: int
    end_line: int


@dataclass(frozen=True)
class ResolvedParam:
    """``origins`` has several entries when ``${EXTENDED}`` inserted an inherited value."""

    key: str
    value: str
    origins: tuple[Origin, ...]


@dataclass(frozen=True)
class ResolvedList:
    key: str
    values: tuple[str, ...]
    pairs: tuple[ResolvedParam, ...]
    origins: tuple[Origin, ...]


@dataclass(frozen=True)
class ResolvedBlock:
    """``origins`` lists every definition that was merged, the winning one last."""

    key: str
    name: str | None
    items: tuple[Resolved, ...]
    origins: tuple[Origin, ...]


Resolved = ResolvedParam | ResolvedList | ResolvedBlock


@dataclass(frozen=True)
class Parent:
    """An object named in ``extends``, and where."""

    name: str
    origin: Origin


@dataclass(frozen=True)
class ResolvedObject:
    """A view, explore or dashboard, with what it inherits. ``parents`` are in order: last wins.

    ``missing`` are the parents that are not in the model.
    """

    kind: str
    name: str
    items: tuple[Resolved, ...]
    parents: tuple[Parent, ...]
    origins: tuple[Origin, ...]
    extension_required: bool
    missing: tuple[Parent, ...] = ()


@dataclass(frozen=True)
class ResolvedModel:
    """``persist_with`` is written for the whole model, in the model or in files it includes."""

    name: str
    views: dict[str, ResolvedObject]
    explores: dict[str, ResolvedObject]
    dashboards: dict[str, ResolvedObject]
    datagroups: dict[str, ResolvedBlock]
    persist_with: tuple[ResolvedParam, ...]
    diagnostics: tuple[Diagnostic, ...]


def resolve_model(project: Project, model: Model) -> ResolvedModel:
    return _Resolver(project, model).resolve()


# dimension_group is not here: its own name is not a field, only the names it generates are
_FIELD_NAMES = rules.FIELD_KINDS - {"dimension_group"}
_KINDS = ("view", "explore", "dashboard")
_EXTENDED = f"${{{rules.EXTENDED}}}"


@dataclass
class _Definition:
    """Everything written about one name: the object itself and its refinements, in order."""

    base: tuple[Block, str] | None = None
    refinements: list[tuple[Block, str]] = field(default_factory=list)


class _Resolver:
    def __init__(self, project: Project, model: Model) -> None:
        self.project = project
        self.model = model
        self.definitions: dict[tuple[str, str], _Definition] = {}
        self.datagroups: dict[str, ResolvedBlock] = {}
        self.persist_with: list[ResolvedParam] = []
        self.resolved: dict[tuple[str, str], ResolvedObject] = {}
        self.in_progress: list[tuple[str, str]] = []
        self.diagnostics: set[Diagnostic] = set()

    def resolve(self) -> ResolvedModel:
        self._collect()
        for (kind, name), definition in sorted(self.definitions.items(), key=lambda d: d[0]):
            if definition.base:
                self._object(kind, name)
            self._check_refinements(kind, name, definition)
        ordered = sorted(self.diagnostics, key=lambda d: (d.file, d.line, d.code, d.message))
        objects = sorted(self.resolved.items())
        return ResolvedModel(
            self.model.name,
            {name: item for (kind, name), item in objects if kind == "view"},
            {name: item for (kind, name), item in objects if kind == "explore"},
            {name: item for (kind, name), item in objects if kind == "dashboard"},
            self.datagroups,
            tuple(self.persist_with),
            tuple(ordered),
        )

    def _collect(self) -> None:
        for file in self.model.files:
            parsed = self.project.files.get(file)
            for item in parsed.items if parsed else ():
                if item.key in ("datagroup", "persist_with"):
                    self._caching(_convert(item, self.model.name, file))
                if not isinstance(item, Block) or item.key not in _KINDS:
                    continue
                name = item.name or ""
                key = (item.key, name.removeprefix("+"))
                definition = self.definitions.setdefault(key, _Definition())
                if name.startswith("+"):
                    definition.refinements.append((item, file))
                elif definition.base is None:
                    definition.base = (item, file)
                else:
                    first, first_file = definition.base
                    place = _origin(first, name, first_file)
                    self._report_twice(item.key, name, _origin(item, name, file), place)

    def _caching(self, item: Resolved) -> None:
        if isinstance(item, ResolvedParam):
            self.persist_with.append(item)
        elif isinstance(item, ResolvedBlock) and item.name:
            first = self.datagroups.setdefault(item.name, item)
            if first is not item:
                self._report_twice(item.key, item.name, item.origins[0], first.origins[0])

    def _report_twice(self, kind: str, name: str, origin: Origin, first: Origin) -> None:
        message = (
            f"{kind.capitalize()} '{name}' is defined twice in model '{self.model.name}'. "
            f"This one is ignored; the first is in {first.file}, line {first.start_line}"
        )
        self._report("LKML-E003", origin.file, origin.start_line, message)

    def _check_refinements(self, kind: str, name: str, definition: _Definition) -> None:
        final = False
        files = {file for _, file in definition.refinements}
        for block, file in definition.refinements:
            line = block.start_line
            if definition.base is None:
                message = f"Refined {kind} '{name}' is not in model '{self.model.name}'"
                self._report("LKML-W003", file, line, message)
                continue
            if final:
                message = f"{kind.capitalize()} '{name}' is refined after its final refinement"
                self._report("LKML-E005", file, line, message)
            if len(files) > 1 and file in self.model.unordered:
                message = (
                    f"{kind.capitalize()} '{name}' is refined in several files, and this one is "
                    "included with a wildcard, so Looker does not define which refinement wins"
                )
                self._report("LKML-W007", file, line, message)
            flag = block.param("final")
            final = final or (flag is not None and flag.value == "yes")

    def _object(self, kind: str, name: str) -> ResolvedObject | None:
        key = (kind, name)
        definition = self.definitions.get(key)
        if key in self.resolved or definition is None or definition.base is None:
            return self.resolved.get(key)
        self.in_progress.append(key)
        # Order from the docs: extends of the object, extends of its refinements, the object
        # itself, its refinements. Each step overrides the ones before.
        definitions = [definition.base, *definition.refinements]
        items: tuple[Resolved, ...] = ()
        parents: dict[str, Parent] = {}
        missing: list[Parent] = []
        for block, file in definitions:
            for parent in _parents(block, name, file):
                target = self._parent(kind, name, parent)
                if target:
                    items = self._merge(items, target.items, kind)
                    parents.pop(parent.name, None)
                    parents[parent.name] = parent
                elif (kind, parent.name) not in self.in_progress:
                    missing.append(parent)
        for i, (block, file) in enumerate(definitions):
            own = self._convert(block, name, file)
            items = self._merge(items, own, kind, is_refinement=i > 0)
        self._check_field_names(items)
        self.in_progress.pop()

        extension = definition.base[0].param("extension")
        self.resolved[key] = ResolvedObject(
            kind,
            name,
            items,
            tuple(parents.values()),
            tuple(_origin(block, name, file) for block, file in definitions),
            extension is not None and extension.value == "required",
            tuple(missing),
        )
        return self.resolved[key]

    def _parent(self, kind: str, name: str, parent: Parent) -> ResolvedObject | None:
        file, line = parent.origin.file, parent.origin.start_line
        if (kind, parent.name) in self.in_progress:
            message = f"Circular extends: '{name}' and '{parent.name}' extend each other"
            if name == parent.name:
                message = f"Circular extends: '{name}' extends itself"
            self._report("LKML-W004", file, line, message)
            return None
        target = self._object(kind, parent.name)
        if target is None:
            message = (
                f"{kind.capitalize()} '{parent.name}', extended by '{name}', is not in model "
                f"'{self.model.name}'. Check its name and the includes"
            )
            self._report("LKML-W002", file, line, message)
        return target

    def _convert(self, block: Block, owner: str, file: str) -> tuple[Resolved, ...]:
        """The items of a view or explore as written, without the ones about itself."""
        items: list[Resolved] = []
        seen: set[tuple[str, str]] = set()
        for item in block.items:
            if item.key in rules.NOT_INHERITED:
                continue
            if isinstance(item, Block) and item.name:
                if (item.key, item.name) in seen:
                    self._report_duplicate(item.name, owner, file, item.start_line)
                    continue
                seen.add((item.key, item.name))
            items.append(_convert(item, owner, file))
        return tuple(items)

    def _check_field_names(self, items: Iterable[Resolved]) -> None:
        seen: set[str] = set()
        for item in items:
            if isinstance(item, ResolvedBlock) and item.name and item.key in _FIELD_NAMES:
                if item.name in seen:
                    origin = item.origins[-1]
                    self._report_duplicate(item.name, origin.owner, origin.file, origin.start_line)
                seen.add(item.name)

    def _merge(
        self,
        base: tuple[Resolved, ...],
        over: tuple[Resolved, ...],
        inside: str,
        *,
        is_refinement: bool = False,
        reported: bool = False,
    ) -> tuple[Resolved, ...]:
        """Put ``over`` on top of ``base``. Both are the items of a block of type ``inside``.

        ``reported`` is set inside a block that was already reported as undocumented.
        """
        # Each slot is a place in the result, so that an overridden item keeps its place
        slots: list[list[Resolved]] = [[item] for item in base]
        places: dict[tuple[str, str | None], list[int]] = {}
        for place, item in enumerate(base):
            places.setdefault(_identity(item), []).append(place)
        additive = rules.ADDITIVE.get(inside, set())
        groups: dict[tuple[str, str | None], list[Resolved]] = {}
        for item in over:
            groups.setdefault(_identity(item), []).append(item)
        for identity, new in groups.items():
            key, name = identity
            found = places.get(identity, [])
            old = [base[place] for place in found]
            if name is None and key in additive:
                # A shared ancestor can bring the same value in twice
                slots.append([item for item in new if item not in old])
                continue
            if not old:
                slots.append([self._extended(None, item) for item in new])
                continue
            unclear = not reported and _is_undocumented(old[0], inside)
            if unclear:
                self._report_undocumented(new[-1])
            for place in found:
                slots[place] = []
            if len(old) == len(new) == 1:
                slots[found[0]] = [
                    self._combine(old[0], new[0], is_refinement, reported or unclear)
                ]
            else:
                slots[found[0]] = new
        return tuple(item for slot in slots for item in slot)

    def _combine(
        self, old: Resolved, new: Resolved, is_refinement: bool, reported: bool
    ) -> Resolved:
        if isinstance(old, ResolvedBlock) and isinstance(new, ResolvedBlock):
            if old.name != new.name:
                return new
            items = self._merge(
                old.items, new.items, new.key, is_refinement=is_refinement, reported=reported
            )
            return replace(new, items=items, origins=_join(old.origins, new.origins))
        combined = self._extended(old, new)
        if is_refinement and combined.origins != new.origins:
            self._report_undocumented(new)
        return combined

    def _extended(self, old: Resolved | None, new: Resolved) -> Resolved:
        """Fill in ``${EXTENDED}`` and ``EXTENDED*`` with the value that ``new`` overrides."""
        if isinstance(new, ResolvedBlock):
            return replace(new, items=tuple(self._extended(None, item) for item in new.items))
        if isinstance(new, ResolvedParam):
            if new.key != "sql" or _EXTENDED not in new.value:
                return new
            if isinstance(old, ResolvedParam):
                value = new.value.replace(_EXTENDED, old.value)
                return replace(new, value=value, origins=_join(old.origins, new.origins))
        else:
            if rules.EXTENDED_LIST not in new.values:
                return new
            if isinstance(old, ResolvedList):
                at = new.values.index(rules.EXTENDED_LIST)
                values = (*new.values[:at], *old.values, *new.values[at + 1 :])
                return replace(new, values=values, origins=_join(old.origins, new.origins))
        origin = new.origins[-1]
        message = f"'{new.key}' uses EXTENDED, but '{origin.owner}' does not inherit a value for it"
        self._report("LKML-W002", origin.file, origin.start_line, message)
        return new

    def _report_undocumented(self, item: Resolved) -> None:
        origin = item.origins[-1]
        message = (
            f"Looker's documentation does not say how '{item.key}' combines with the one it "
            "overrides here. The result may differ from Looker"
        )
        self._report("LKML-I003", origin.file, origin.start_line, message)

    def _report_duplicate(self, name: str, owner: str, file: str, line: int) -> None:
        self._report("LKML-E004", file, line, f"'{name}' is defined twice in '{owner}'")

    def _report(self, code: str, file: str, line: int, message: str) -> None:
        severity = {"E": Severity.ERROR, "W": Severity.WARNING, "I": Severity.INFO}[code[5]]
        self.diagnostics.add(Diagnostic(code, severity, file, line, message))


def _parents(block: Block, owner: str, file: str) -> list[Parent]:
    """Both ``extends: [a, b]`` and ``extends: a`` are used in Looker's documentation."""
    parents: list[Parent] = []
    for item in block.items:
        if item.key == "extends" and not isinstance(item, Block):
            names = item.values if isinstance(item, ListParam) else (item.value,)
            parents += [Parent(name, _origin(item, owner, file)) for name in names]
    return parents


def _convert(item: Item, owner: str, file: str) -> Resolved:
    origins = (_origin(item, owner, file),)
    if isinstance(item, Param):
        return ResolvedParam(item.key, item.value, origins)
    if isinstance(item, ListParam):
        pairs = tuple(ResolvedParam(p.key, p.value, (_origin(p, owner, file),)) for p in item.pairs)
        return ResolvedList(item.key, item.values, pairs, origins)
    items = tuple(_convert(i, owner, file) for i in item.items)
    return ResolvedBlock(item.key, item.name, items, origins)


def _origin(item: Item, owner: str, file: str) -> Origin:
    return Origin(owner, file, item.start_line, item.end_line)


def _identity(item: Resolved) -> tuple[str, str | None]:
    """Items with the same identity override each other."""
    name = (
        item.name
        if isinstance(item, ResolvedBlock) and item.key not in rules.SINGLE_BLOCKS
        else None
    )
    return item.key, name


def _is_undocumented(item: Resolved, inside: str) -> bool:
    """Whether the documentation leaves open what happens when parent and child both have this.

    It covers plain parameters, fields, sets and derived tables. Joins and always_filter were
    confirmed in Looker.
    """
    if isinstance(item, ResolvedBlock):
        return item.key not in rules.FIELD_KINDS | rules.MERGED_BLOCKS
    # Documented as additive for dimensions, but not for these kinds of field
    return inside in ("dimension_group", "filter", "parameter") and item.key == "filters"


def _join(old: tuple[Origin, ...], new: tuple[Origin, ...]) -> tuple[Origin, ...]:
    return (*(o for o in old if o not in new), *new)
