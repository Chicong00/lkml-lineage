"""What one object uses, and what uses it."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable, Iterator
from dataclasses import dataclass

from lkml_lineage import looker_rules as rules
from lkml_lineage.graph import Edge, Graph, Node, only_displays

# They are drawn as boxes. Everything else is a row in the box of its view, explore or dashboard
BOXES = {"dashboard", "datagroup", "explore", "model", "pdt", "table", "unresolved", "view"}
# They are counted in "+3 more" when they are not shown
_COUNTED = rules.FIELD_KINDS | {"dashboard_filter", "tile"}
CONTAINS = "contains"
LIMIT = 200


@dataclass(frozen=True)
class Item:
    """``uses``: the chosen object uses it. ``used_by``: it uses the chosen object.

    Both are true in a circle. Neither is true for the box around a row, and for a field that is
    only shown because its view is opened. ``hidden`` counts the fields of a view that are not
    shown.
    """

    node: Node
    uses: bool = False
    used_by: bool = False
    hidden: int = 0


@dataclass(frozen=True)
class Arrow:
    """All links from one shown object to another. The source needs the target."""

    source: str
    target: str
    kinds: tuple[str, ...]
    conditional: bool
    only_displays: bool
    resolved: bool


@dataclass(frozen=True)
class Lineage:
    """``explores`` are those that use the view of a field and do not leave the field out.
    ``total`` counts what was found, which is more than what is shown when the limit was reached.
    ``uses`` and ``used_by`` have, for each object that was found, the one before it on the
    shortest way from the focus."""

    focus: Node
    level: str  # "fields", or "objects": links of fields are joined into their views
    items: tuple[Item, ...]
    arrows: tuple[Arrow, ...]
    explores: tuple[str, ...]
    total: int
    uses: dict[str, str]
    used_by: dict[str, str]


def nodes_at(graph: Graph, file: str, line: int) -> list[Node]:
    """The innermost object around a line: one for each model that includes the file."""
    nodes = {node.id: node for node in graph.nodes}
    found: dict[str, list[tuple[int, int, Node]]] = defaultdict(list)
    for node in graph.nodes:
        if node.kind == "model" or node.origin != "defined":
            continue
        for place in node.locations:
            if place.file == file and place.start_line <= line <= place.end_line:
                size = place.end_line - place.start_line
                found[_model(node.id)].append((size, -node.id.count("."), node))
    result = []
    for matches in found.values():
        best = min(match[:2] for match in matches)
        inner = [node for *key, node in matches if tuple(key) == best]
        # Several on one line: the line does not say which one, but it does say which view
        result.append(inner[0] if len(inner) == 1 else nodes[inner[0].parent or inner[0].id])
    if not result:
        result = [n for n in graph.nodes if n.kind == "model" and n.locations[0].file == file]
    return sorted(result, key=lambda node: node.id)


def search(graph: Graph, text: str) -> list[tuple[Node, str]]:
    """Objects whose name, view and kind contain every word, the best match of the name first."""
    words = text.lower().replace(".", " ").split()
    names = {node.id: node.name for node in graph.nodes}
    found = []
    for node in graph.nodes:
        if not words or node.kind == "unresolved":
            continue
        is_row = node.kind not in BOXES and node.parent
        label = f"{names[node.parent or '']}.{node.name}" if is_row else node.name
        where = f"{label} {node.kind}".lower()
        if not all(word in where for word in words):
            continue
        name, last = node.name.lower(), words[-1]
        rank = 0 if name == last else 1 if name.startswith(last) else 2 if last in name else 3
        key = (rank, node.origin == "inherited", bool(is_row), label, node.id)
        found.append((key, node, label))
    return [(node, label) for _, node, label in sorted(found, key=lambda match: match[0])]


def lineage(  # noqa: PLR0913
    graph: Graph,
    node_id: str,
    up: int | None,
    down: int | None,
    limit: int = LIMIT,
    *,
    opened: Collection[str] = (),
) -> Lineage:
    """Follow at most ``up`` links to what the node uses and ``down`` to what uses it.

    All fields are shown of the views in ``opened``.

    Raises KeyError when there is no such node.
    """
    nodes = {node.id: node for node in graph.nodes}
    focus = nodes[node_id]
    fields = focus.kind not in BOXES
    arrows = _arrows(_links(graph, nodes, focus), nodes, fields)
    uses = _walk(node_id, arrows, nodes, up, fields, forward=True)
    used_by = _walk(node_id, arrows, nodes, down, fields, forward=False)

    distance = {key: steps for key, (steps, _) in uses.items()}
    for key, (steps, _) in used_by.items():
        distance[key] = min(steps, distance.get(key, steps))
    shown = set(sorted(distance, key=lambda key: (distance[key], key))[:limit]) | {node_id}
    around = {_box(nodes, key) for key in shown} - shown
    others: dict[str, list[str]] = defaultdict(list)
    for node in graph.nodes:
        # A timeframe is not a row of its own: its dimension_group is
        if node.kind in _COUNTED and node.origin != "generated" and node.id not in shown:
            box = _box(nodes, node.id)
            if box in shown or box in around:
                others[box].append(node.id)
    shown |= {key for box in opened for key in others.pop(box, [])}
    explores: set[str] = set()
    if fields:
        box = _box(nodes, node_id)
        users = [e.source for e in graph.edges if e.kind == "joins" and e.target == box]
        explores = {_box(nodes, user) for user in users} - graph.left_out.get(node_id, set())
    return Lineage(
        focus,
        "fields" if fields else "objects",
        tuple(
            Item(nodes[key], key in uses, key in used_by, len(others.get(key, ())))
            for key in sorted(shown | around)
        ),
        tuple(a for a in arrows if a.source in shown and a.target in shown),
        tuple(sorted(explores)),
        len(distance),
        {key: before for key, (_, before) in uses.items()},
        {key: before for key, (_, before) in used_by.items()},
    )


def _links(graph: Graph, nodes: dict[str, Node], focus: Node) -> Iterator[tuple[Edge, str]]:
    """The links to follow, with the name of their kind."""
    for edge in graph.edges:
        # Every view is included by its model, and a comment does not need anything. A name that
        # only leaves something out is not a use, but a broken link if it names nothing
        left_out = edge.attrs.get("excluded") and edge.resolved
        if edge.kind != "includes" and not edge.attrs.get("in_sql_comment") and not left_out:
            yield edge, edge.kind
    if focus.kind == "model":
        for node in graph.nodes:
            if node.kind == "explore" and node.parent == focus.id:
                yield Edge(focus.id, node.id, CONTAINS, 0, True, (), {}), CONTAINS


def _arrows(
    links: Iterable[tuple[Edge, str]], nodes: dict[str, Node], fields: bool
) -> tuple[Arrow, ...]:
    found: dict[tuple[str, str], list[tuple[Edge, str]]] = defaultdict(list)
    for edge, kind in links:
        ends = (edge.source, edge.target)
        if not fields:
            ends = (_box(nodes, edge.source), _box(nodes, edge.target))
        if ends[0] != ends[1]:
            found[ends].append((edge, kind))
    return tuple(
        Arrow(
            *ends,
            tuple(sorted({kind for _, kind in found[ends]})),
            all(e.kind == "conditional_ref" or e.attrs.get("conditional") for e, _ in found[ends]),
            all(only_displays(edge) for edge, _ in found[ends]),
            all(edge.resolved for edge, _ in found[ends]),
        )
        for ends in sorted(found)
    )


def _walk(  # noqa: PLR0913
    start: str,
    arrows: tuple[Arrow, ...],
    nodes: dict[str, Node],
    depth: int | None,
    fields: bool,
    *,
    forward: bool,
) -> dict[str, tuple[int, str]]:
    """For every node that is reached, how far it is and the node before it. Without the start."""
    following: dict[str, list[tuple[str, bool]]] = defaultdict(list)
    for arrow in arrows:
        here, there = (arrow.source, arrow.target) if forward else (arrow.target, arrow.source)
        # A field does not need everything that its view needs, so its lineage ends at a box
        ends = arrow.only_displays or (fields and _ends_at(nodes[there]))
        following[here].append((there, ends))
    reached, displayed = {start: (0, "")}, dict[str, tuple[int, str]]()
    current, steps = [start], 0
    while current and (depth is None or steps < depth):
        steps += 1
        found = []
        for here in current:
            for there, ends in following[here]:
                if ends:
                    displayed.setdefault(there, (steps, here))
                elif there not in reached:
                    reached[there] = (steps, here)
                    found.append(there)
        current = found
    del reached[start]
    displayed.pop(start, None)
    return {**displayed, **reached}


def _ends_at(node: Node) -> bool:
    return node.kind in BOXES or node.kind == "join"


def _box(nodes: dict[str, Node], node_id: str) -> str:
    node = nodes[node_id]
    return node_id if node.kind in BOXES or not node.parent else node.parent


def _model(node_id: str) -> str:
    return node_id.split(".", 1)[0]
