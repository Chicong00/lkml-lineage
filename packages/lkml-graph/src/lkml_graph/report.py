"""List a comparison as plain text (docs/designs/diff.md section 4). It only states facts."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from lkml_graph import looker_rules as rules
from lkml_graph.diff import BROKEN, RELATED, Diff
from lkml_graph.graph import Node
from lkml_graph.model import printable
from lkml_graph.resolve import Origin


@dataclass(frozen=True)
class Row:
    """One line. ``status`` is ``added``, ``modified: sql``, ``deleted``, ``broken`` or the like."""

    name: str
    status: str
    location: Origin | None
    path: tuple[str, ...] = ()  # from the change to this object


class Rows:
    """The content of a report. A view used by two models is listed once."""

    def __init__(self, diff: Diff) -> None:
        self.label = Labels(diff.nodes)
        implied = Counter(c.part_of for c in diff.changes if c.part_of)
        self.changed = _unique(
            Row(self.label(c.node.id), _status(c.status, c.parameters, implied[c.node.id]), place)
            for c in diff.changes
            if c.part_of is None
            for place in [c.location]
        )
        self.broken = _unique(
            Row(self.label(b.source.id), b.target, b.location) for b in diff.broken
        )
        found: dict[str, Row] = {}
        listed = {b.source.id for b in diff.broken}
        for impact in diff.impacts:  # the strongest first
            is_listed = impact.severity == "broken" and impact.node.id in listed
            if impact.severity != RELATED and not is_listed:
                name = self.label(impact.node.id)
                path = tuple(self.label(hop.node) for hop in impact.why)
                row = Row(name, impact.severity, next(iter(impact.node.locations), None), path)
                found.setdefault(name, row)
        self.affected = list(found.values())
        nodes = [c.node for c in diff.changes] + [i.node for i in diff.impacts]
        self.explores = sorted({node.name for node in nodes if node.kind == "explore"})
        self.dashboards = sorted({node.name for node in nodes if node.kind == "dashboard"})
        self.summary = (
            f"{len(self.changed)} changed, {len(self.broken)} broken "
            f"link{'' if len(self.broken) == 1 else 's'}, "
            f"{len(self.affected)} affected"
        )


class Labels:
    """Short names without the model, unless two models have different objects with that name."""

    def __init__(self, nodes: dict[str, Node]) -> None:
        self.nodes = nodes
        places: dict[str, set[Origin | None]] = defaultdict(set)
        for node in nodes.values():
            places[self.short(node)].add(next(iter(node.locations), None))
        self.ambiguous = {name for name, found in places.items() if len(found) > 1}

    def __call__(self, node_id: str) -> str:
        node = self.nodes[node_id]
        name = self.short(node)
        if name not in self.ambiguous:
            return name
        while node.parent:
            node = self.nodes[node.parent]
        return f"{name} (model {node.name})"

    def short(self, node: Node) -> str:
        """The name without the model."""
        parent = self.nodes.get(node.parent or "")
        if node.kind in rules.FIELD_KINDS and parent:
            return f"{parent.name}.{node.name}"
        if node.kind in ("set", "join", "tile", "dashboard_filter") and parent:
            return f"{node.kind.replace('_', ' ')} {parent.name}.{node.name}"
        return f"{'view' if node.kind == 'pdt' else node.kind} {node.name}"


@dataclass(frozen=True)
class State:
    """What happened to one object. It can be changed and also broken or affected."""

    change: str | None = None  # added, modified, deleted
    parameters: tuple[str, ...] = ()
    severity: str | None = None  # broken, affected, conditional

    @property
    def word(self) -> str:
        """The strongest: a broken object is broken, whatever else happened to it."""
        return BROKEN if self.severity == BROKEN else self.change or self.severity or "affected"


def states(diff: Diff) -> dict[str, State]:
    """Every object that a graph of the changes has to show."""
    changes = {change.node.id: change for change in diff.changes}
    severities = {i.node.id: i.severity for i in diff.impacts if i.severity != RELATED}
    shown = {end for arrow in diff.arrows for end in (arrow.source, arrow.target)}
    shown |= severities.keys() | {key for key, c in changes.items() if c.part_of is None}
    found = {}
    for key in sorted(shown):
        change = changes.get(key)
        status, parameters = (change.status, change.parameters) if change else (None, ())
        found[key] = State(status, parameters, severities.get(key))
    return found


def to_text(diff: Diff, notes: Iterable[str] = ()) -> str:
    """``notes`` come first: which versions were compared, and what is missing."""
    return "\n".join(map(printable, [*notes, *_lines(diff)])) + "\n"


def _lines(diff: Diff) -> Iterator[str]:
    rows = Rows(diff)
    yield rows.summary
    if rows.changed:
        yield from ("", "Changed:")
        for row in rows.changed:
            yield f"  {row.name}  {row.status}  [{place(row.location)}]"
    if rows.broken:
        yield from ("", "Broken links:")
        for row in rows.broken:
            yield f"  {row.name} > {row.status}  [{place(row.location)}]"
    if rows.affected:
        yield from ("", "Affected:")
        for row in rows.affected:
            status = "" if row.status == "affected" else f"  {row.status}"
            yield f"  {' > '.join(row.path)}{status}  [{place(row.location)}]"
    if rows.explores:
        yield from ("", f"Explores: {', '.join(rows.explores)}")
    if rows.dashboards:
        yield from ("", f"Dashboards: {', '.join(rows.dashboards)}")
    # Broken links are listed above
    problems = [d for d in diff.problems if d.code != "LKML-W001"]
    if problems:
        yield from ("", "New problems:")
        for d in problems:
            yield f"  {d.file}:{d.line}: {d.severity.value} {d.code}: {d.message}"


def place(origin: Origin | None) -> str:
    return f"{origin.file}:{origin.start_line}" if origin else "no location"


def _status(status: str, parameters: tuple[str, ...], implied: int) -> str:
    details = f": {', '.join(parameters)}" if parameters else ""
    return status + details + (f" (+{implied} inside or inherited)" if implied else "")


def _unique(rows: Iterable[Row]) -> list[Row]:
    return list(dict.fromkeys(rows))
