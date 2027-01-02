"""Compare two graphs: what changed, what depends on it, and what is broken.

A link points from the thing that needs something to the thing it needs, so a change travels
against the links.
"""

from __future__ import annotations

import heapq
import json
from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from lkml_lineage import looker_rules as rules
from lkml_lineage.definition import Effect, Part
from lkml_lineage.graph import Edge, Graph, Node, only_displays
from lkml_lineage.model import Diagnostic
from lkml_lineage.resolve import Origin

DIFF_VERSION = 1

# From strongest to weakest
BROKEN, AFFECTED, CONDITIONAL, RELATED = SEVERITIES = (
    *("broken", "affected"),
    "conditional",  # through Liquid, or a join that only some queries use
    "related",  # only contains or displays it
)
_VIEWS = {"view", "pdt"}
_WITH_VALUES = {"dimension", "dimension_group", "measure"}
# A table is seen at the view that uses it, and a model has nothing of its own to compare
_NOT_COMPARED = {"model", "table", "unresolved"}

Key = tuple[str, str, str]  # source, kind, target


@dataclass(frozen=True)
class Change:
    """``parameters`` are the changed ones. ``part_of`` is the change that already implies this one,
    such as the deleted view of a deleted field."""

    node: Node
    status: str  # added, modified, deleted
    parameters: tuple[str, ...] = ()
    part_of: str | None = None
    location: Origin | None = None


@dataclass(frozen=True)
class BrokenLink:
    """A link that now leads nowhere. ``cause`` is the deleted object, if that is the reason."""

    source: Node
    target: str
    kind: str
    severity: str
    via: tuple[str, ...]
    cause: Node | None
    location: Origin | None


@dataclass(frozen=True)
class Hop:
    """``link`` is how the change came here from the hop before: a kind of link, ``table`` from a
    view to its fields, or ``contains`` from an object to what it is in."""

    node: str
    link: str | None


@dataclass(frozen=True)
class Impact:
    node: Node
    severity: str
    why: tuple[Hop, ...]  # from the change to this node


@dataclass(frozen=True)
class Arrow:
    """How a change travels. ``source`` is needed by ``target``: the opposite of a link."""

    source: str
    target: str
    conditional: bool


@dataclass(frozen=True)
class Stopped:
    """A child that is not affected, because it replaces the changed parameters."""

    node: Node
    parent: str
    parameters: tuple[str, ...]


@dataclass(frozen=True)
class Diff:
    changes: tuple[Change, ...]
    broken: tuple[BrokenLink, ...]
    impacts: tuple[Impact, ...]
    arrows: tuple[Arrow, ...]  # between the changed, broken and affected nodes
    stopped: tuple[Stopped, ...]
    problems: tuple[Diagnostic, ...]  # only the new ones
    nodes: dict[str, Node]  # every node of both graphs


def compare(base: Graph, head: Graph, depth: int | None = None) -> Diff:
    return _Comparison(base, head, depth).run()


@dataclass(frozen=True)
class _Side:
    nodes: dict[str, Node]
    links: dict[Key, Edge]
    needs: dict[str, list[Edge]]
    used_by: dict[str, list[Edge]]
    left_out: Mapping[str, frozenset[str]]

    @classmethod
    def of(cls, graph: Graph) -> _Side:
        needs: dict[str, list[Edge]] = defaultdict(list)
        used_by: dict[str, list[Edge]] = defaultdict(list)
        for edge in graph.edges:
            needs[edge.source].append(edge)
            used_by[edge.target].append(edge)
        links = {(e.source, e.kind, e.target): e for e in graph.edges}
        nodes = {n.id: n for n in graph.nodes}
        return cls(nodes, links, needs, used_by, graph.left_out)


class _Comparison:
    def __init__(self, base: Graph, head: Graph, depth: int | None) -> None:
        self.base, self.head, self.depth = _Side.of(base), _Side.of(head), depth
        self.old_problems, self.new_problems = base.diagnostics, head.diagnostics
        self.fields: dict[str, list[str]] = defaultdict(list)
        for node in head.nodes:
            if node.kind in _WITH_VALUES and node.parent:
                self.fields[node.parent].append(node.id)
        self.changes: dict[str, Change] = {}
        self.changed_parts: dict[str, dict[str, bool]] = {}  # parameter -> is it its own change
        self.severity: dict[str, str] = {}
        self.why: dict[str, tuple[str, str]] = {}
        self.waiting: dict[str, list[tuple[int, str, str, str]]] = {s: [] for s in SEVERITIES}

    def run(self) -> Diff:
        self._find_added_and_deleted()
        for node_id in self._common():
            self.changed_parts[node_id] = self._changed_parts(node_id)
        for node_id in self._common():
            self._find_modified(node_id)
        broken = tuple(self._broken_links())
        for level in SEVERITIES[:-1]:
            self._spread(level)
        self._expose()
        nodes = {**self.base.nodes, **self.head.nodes}
        impacts = [
            Impact(nodes[node_id], severity, self._path(node_id))
            for node_id, severity in self.severity.items()
            if node_id in self.why or node_id not in self.changes or severity == BROKEN
        ]
        return Diff(
            tuple(self.changes[key] for key in sorted(self.changes)),
            tuple(sorted(broken, key=lambda b: (SEVERITIES.index(b.severity), b.source.id))),
            tuple(sorted(impacts, key=lambda i: (SEVERITIES.index(i.severity), i.node.id))),
            tuple(self._arrows(broken)),
            tuple(self._stopped()),
            tuple(self._problems()),
            nodes,
        )

    # --- what changed ---

    def _common(self) -> list[str]:
        return [
            node_id
            for node_id, node in self.head.nodes.items()
            if node_id in self.base.nodes and node.kind not in _NOT_COMPARED
        ]

    def _find_added_and_deleted(self) -> None:
        for status, side, other in (
            ("added", self.head, self.base),
            ("deleted", self.base, self.head),
        ):
            only = {
                node_id
                for node_id, node in side.nodes.items()
                if node_id not in other.nodes and node.kind not in _NOT_COMPARED
            }
            for node_id in only:
                node = side.nodes[node_id]
                part_of = self._part_of(node, side, only)
                location = node.locations[0] if node.locations else None
                self.changes[node_id] = Change(node, status, (), part_of, location)

    def _part_of(self, node: Node, side: _Side, only: set[str]) -> str | None:
        if node.parent in only:
            return node.parent
        for edge in side.needs[node.id]:
            if edge.kind == "derives_from" and edge.target in only and node.origin == "generated":
                return edge.target
        if node.origin == "defined":
            return None
        for parent_id in self._parents(node, side):
            if parent_id in only:
                return parent_id
        container = node.parent or ""
        old, new = self.base.nodes.get(container), self.head.nodes.get(container)
        if old and new and old.definition.get("extends") != new.definition.get("extends"):
            return container
        return None

    def _parents(self, node: Node, side: _Side) -> Iterator[str]:
        """The same object in the views or explores that its own one extends. The last one wins."""
        is_member = node.kind not in _VIEWS | {"explore", "dashboard"}
        container = node.parent if is_member and node.parent else node.id
        rest = node.id.removeprefix(container)
        extended = [e for e in side.needs[container] if e.kind == "extends" and e.resolved]
        for edge in sorted(extended, key=lambda e: -e.ordinal):
            yield edge.target + rest

    def _changed_parts(self, node_id: str) -> dict[str, bool]:
        old, new = self.base.nodes[node_id].definition, self.head.nodes[node_id].definition
        result: dict[str, bool] = {}
        for key in sorted(old.keys() | new.keys()):
            before, after = old.get(key), new.get(key)
            if before and after and before.digest == after.digest:
                continue
            if key == "extends" and self._lost_parent(node_id):
                continue  # a broken link, not a change
            result[key] = any(part.own for part in (before, after) if part)
        return result

    def _lost_parent(self, node_id: str) -> bool:
        missing = [e for e in self.head.needs[node_id] if e.kind == "extends" and not e.resolved]
        return bool(missing) and not any(
            (e.source, e.kind, e.target) not in self.base.links
            for e in self.head.needs[node_id]
            if e.kind == "extends" and e.resolved
        )

    def _is_own(self, node_id: str, key: str) -> bool:
        """Whether a changed parameter was changed here, and not in something it inherits from."""
        if not self.changed_parts[node_id][key]:
            return False
        parts = [side.nodes[node_id].definition.get(key) for side in (self.base, self.head)]
        if all(part and part.mixed for part in parts):  # such as ${EXTENDED}
            return self._changed_parent(node_id, key) is None
        return True

    def _changed_parent(self, node_id: str, key: str) -> str | None:
        for parent_id in self._parents(self.head.nodes[node_id], self.head):
            if key in self.changed_parts.get(parent_id, ()):
                return parent_id
        return None

    def _has_effect(self, node_id: str, key: str) -> bool:
        parts = [side.nodes[node_id].definition.get(key) for side in (self.base, self.head)]
        if key.startswith("derived_column "):
            return all(parts)  # a new one changes nothing that exists
        return any(part.effect is Effect.VALUE for part in parts if part)

    def _find_modified(self, node_id: str) -> None:
        node = self.head.nodes[node_id]
        changed = self.changed_parts[node_id]
        links = self._changed_links(node_id)
        named_in = {name for edge in links for name in edge.attrs.get("via", ())}
        own = [
            key
            for key in changed
            if self._is_own(node_id, key)
            and (key == "extends" or key in named_in or self._has_effect(node_id, key))
        ]
        if own:
            location = self._place(node_id, own)
            self.changes[node_id] = Change(node, "modified", tuple(own), None, location)
        if any(self._has_effect(node_id, key) for key in own):
            self._wait(AFFECTED, 0, node_id)
            return
        inherited = [k for k in changed if k not in own and self._has_effect(node_id, k)]
        for key in inherited:
            cause = self._changed_parent(node_id, key)
            if cause is None and node.parent in self.changed_parts:
                container = self.changed_parts[node.parent]
                cause = node.parent if "extends" in container else None
            if cause:
                self._wait(AFFECTED, self._generation(node_id, key), node_id, cause, "extends")
            elif not self._is_own(node_id, key):
                self._wait(AFFECTED, 1, node_id)
        if changed:
            return
        for edge in links:  # the same text now means something else
            if self._cap(edge, AFFECTED) == AFFECTED:
                if edge.target in self.changes:
                    self._wait(AFFECTED, 1, node_id, edge.target, edge.kind)
                elif self.changed_parts.get(node.parent or ""):  # such as a removed column
                    self._wait(AFFECTED, 1, node_id, node.parent or "", "table")
                else:
                    self._wait(AFFECTED, 1, node_id)

    def _generation(self, node_id: str, key: str) -> int:
        count, parent = 1, self._changed_parent(node_id, key)
        while parent and not self._is_own(parent, key):
            count, parent = count + 1, self._changed_parent(parent, key)
        return count

    def _place(self, node_id: str, keys: list[str]) -> Origin | None:
        def find(side: _Side, key: str) -> Part | None:
            return side.nodes[node_id].definition.get(key)

        for key in sorted(keys, key=lambda k: not self._has_effect(node_id, k)):
            part = find(self.head, key)
            if part:
                return part.origin
        locations = self.head.nodes[node_id].locations  # the parameter was removed
        return locations[0] if locations else None

    def _changed_links(self, node_id: str) -> list[Edge]:
        """Links that are new or gone, without the ones that broke or were broken before."""
        found = []
        for side, other in ((self.base, self.head), (self.head, self.base)):
            for edge in side.needs[node_id]:
                same = (edge.source, edge.kind, edge.target) in other.links
                exists = edge.target in other.nodes or other is self.base
                if not same and edge.resolved and edge.kind != "extends" and exists:
                    found.append(edge)
        return found

    # --- what is broken ---

    def _broken_links(self) -> Iterator[BrokenLink]:
        for key, edge in self.head.links.items():
            if edge.resolved or key in self.base.links:
                continue
            source, target = self.head.nodes[edge.source], self.head.nodes[edge.target]
            cause = self._cause(edge, target.name)
            level = self._cap(edge, BROKEN) or RELATED
            via = tuple(edge.attrs.get("via", ()))
            place = edge.locations[0] if edge.locations else None
            yield BrokenLink(source, target.name, edge.kind, level, via, cause, place)
            if cause:
                self._wait(level, 1, source.id, cause.id, edge.kind)
            else:
                self._wait(level, 0, source.id)

    def _cause(self, edge: Edge, name: str) -> Node | None:
        name = name.rpartition(".")[2].removesuffix("*")
        for old in self.base.needs[edge.source]:
            change = self.changes.get(old.target)
            if change and change.status == "deleted" and change.node.name == name:
                return change.node
        return None

    # --- what depends on it ---

    def _wait(self, level: str, distance: int, node: str, why: str = "", link: str = "") -> None:
        heapq.heappush(self.waiting[level], (distance, node, why, link))

    def _spread(self, level: str) -> None:
        queue = self.waiting[level]
        while queue:
            distance, node_id, why, link = heapq.heappop(queue)
            if node_id in self.severity or (self.depth is not None and distance > self.depth):
                continue
            change = self.changes.get(node_id)
            if change and change.status == "added" and level != BROKEN:
                continue  # it was written with the change in mind
            self.severity[node_id] = level
            if why:
                self.why[node_id] = (why, link)
            for source, found, kind in self._next(node_id, level):
                self._wait(found, distance + 1, source, node_id, kind)

    def _next(self, node_id: str, level: str) -> Iterator[tuple[str, str, str]]:
        for edge in self.head.used_by[node_id]:
            found = self._cap(edge, level)
            if found:
                yield edge.source, found, edge.kind
        if self.head.nodes[node_id].kind in _VIEWS:  # its table changed, so all its fields did
            for field in self.fields[node_id]:
                yield field, level, "table"

    def _cap(self, edge: Edge, level: str) -> str | None:
        """How strongly a change of ``level`` travels from the target of a link to its source."""
        source, target = self.head.nodes.get(edge.source), self.head.nodes.get(edge.target)
        # A name that only leaves the target out does not carry a change of it
        left_out = edge.attrs.get("excluded") and edge.resolved and level != BROKEN
        ignored = edge.kind == "includes" or edge.attrs.get("in_sql_comment") or left_out
        if ignored or source is None:
            return None
        if edge.kind in ("extends", "joins"):
            if not edge.resolved:
                return level
            # Looker only uses a join when a query needs it. An inherited value is compared itself
            return _weakest(level, CONDITIONAL) if target and target.kind == "join" else None
        if source.kind == "tile" and target and target.kind == "explore" and level != BROKEN:
            # A tile is linked to the joins it uses, so the others do not matter to it
            is_from_join = self.why.get(target.id, ("", ""))[1] == "joins"
            if is_from_join and self.severity.get(target.id) == CONDITIONAL:
                return None
        via = set(edge.attrs.get("via", ()))
        # The fields that read a column are linked themselves
        is_column = via == {"column"} and source.kind in _VIEWS and level != BROKEN
        if only_displays(edge) or is_column:
            return RELATED
        conditional = edge.kind == "conditional_ref" or edge.attrs.get("conditional")
        return _weakest(level, CONDITIONAL) if conditional else level

    def _arrows(self, broken: tuple[BrokenLink, ...]) -> Iterator[Arrow]:
        found: dict[tuple[str, str], bool] = {}
        for node_id, level in self.severity.items():
            if level == RELATED:
                continue
            if node_id in self.why:  # also the ones that are not links, such as "extends"
                found.setdefault((self.why[node_id][0], node_id), False)
            for edge in self.head.used_by[node_id]:
                strength = self._cap(edge, AFFECTED)
                if strength in (AFFECTED, CONDITIONAL):
                    found[node_id, edge.source] = strength == CONDITIONAL
        for link in broken:
            if link.cause and link.severity != RELATED:
                found[link.cause.id, link.source.id] = link.severity == CONDITIONAL
        for source, _ in list(found):
            origin = self.changes.get(source)
            if origin and origin.part_of in self.changes:  # a copy of a deleted field
                found[origin.part_of, source] = False
        for source, target in sorted(found):
            if self.severity.get(target, RELATED) != RELATED or target in self.changes:
                yield Arrow(source, target, found[source, target])

    def _expose(self) -> None:
        """Views, explores and dashboards that contain something changed or affected."""
        self._spread(RELATED)
        for kinds in (_VIEWS | {"join", "explore", "dashboard"}, {"explore"}):
            for node_id in sorted(self.changes.keys() | self.severity.keys()):
                node = self.head.nodes.get(node_id) or self.base.nodes[node_id]
                users = [node.parent] if node.parent else []
                if node.kind in _VIEWS:
                    users = [e.source for e in self.head.used_by[node_id] if e.kind == "joins"]
                for user in users:
                    found = self.head.nodes.get(user)
                    if found and found.kind == "join":
                        found = self.head.nodes.get(found.parent or "")
                    if found is None or found.kind not in kinds or found.id in self.severity:
                        continue
                    if node.kind in _VIEWS and self._offers_none(found.id, node_id):
                        continue
                    if found.id not in self.changes:
                        self.severity[found.id] = RELATED
                        self.why[found.id] = (node_id, "contains")

    def _offers_none(self, explore_id: str, view_id: str) -> bool:
        """Whether an explore leaves out every field that is the reason to list it for a view."""
        if view_id in self.changes:
            return False
        found = [
            key
            for key in self.changes.keys() | self.severity.keys()
            if (node := self.head.nodes.get(key) or self.base.nodes[key]).parent == view_id
            and node.kind in rules.FIELD_KINDS
        ]
        return bool(found) and all(
            explore_id in (self.head if key in self.head.nodes else self.base).left_out.get(key, ())
            for key in found
        )

    def _path(self, node_id: str) -> tuple[Hop, ...]:
        hops: list[Hop] = []
        seen: set[str] = set()
        current = node_id
        while current not in seen:
            seen.add(current)
            why, link = self.why.get(current, ("", ""))
            hops.append(Hop(current, link or None))
            if not why:
                break
            current = why
        return tuple(reversed(hops))

    def _stopped(self) -> Iterator[Stopped]:
        for node_id in self._common():
            node = self.head.nodes[node_id]
            if node.kind not in rules.FIELD_KINDS or node_id in self.changes:
                continue
            if node_id in self.severity:
                continue
            for parent_id in self._parents(node, self.head):
                changed = [
                    key
                    for key in self.changed_parts.get(parent_id, ())
                    if self._has_effect(parent_id, key)
                ]
                if changed:
                    yield Stopped(node, parent_id, tuple(changed))

    def _problems(self) -> Iterator[Diagnostic]:
        """Problems that are new. A moved line does not make a problem new."""
        old = Counter((d.code, d.file, d.message) for d in self.old_problems)
        for problem in self.new_problems:
            key = (problem.code, problem.file, problem.message)
            if old[key]:
                old[key] -= 1
            else:
                yield problem


def _weakest(*levels: str) -> str:
    return max(levels, key=SEVERITIES.index)


# --- output ---


def to_json(diff: Diff, about: dict[str, Any]) -> str:
    """``about`` describes the two versions."""
    document = {
        "diff_version": DIFF_VERSION,
        **about,
        "changes": [
            {
                **_node(change.node),
                "status": change.status,
                "parameters": change.parameters,
                "part_of": change.part_of,
                "source_location": _place(change.location),
            }
            for change in diff.changes
        ],
        "broken": [
            {
                "source": link.source.id,
                "target": link.target,
                "kind": link.kind,
                "severity": link.severity,
                "via": link.via,
                "cause": link.cause.id if link.cause else None,
                "source_location": _place(link.location),
            }
            for link in diff.broken
        ],
        "impacted": [
            {
                **_node(impact.node),
                "severity": impact.severity,
                "why": [{"id": hop.node, "link": hop.link} for hop in impact.why],
                "source_location": _place(next(iter(impact.node.locations), None)),
            }
            for impact in diff.impacts
        ],
        "not_impacted": [
            {"id": s.node.id, "parent": s.parent, "overrides": s.parameters} for s in diff.stopped
        ],
        "new_problems": [
            {
                "code": d.code,
                "severity": d.severity.value,
                "file": d.file,
                "line": d.line,
                "message": d.message,
            }
            for d in diff.problems
        ],
    }
    return json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _node(node: Node) -> dict[str, Any]:
    return {"id": node.id, "kind": node.kind, "name": node.name}


def _place(origin: Origin | None) -> dict[str, Any] | None:
    if origin is None:
        return None
    return {"file": origin.file, "start_line": origin.start_line, "end_line": origin.end_line}
