"""The comparison of two graphs as a graph for the editor (docs/designs/lineage.md section 4)."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from lkml_graph.diff import RELATED, Diff
from lkml_graph.graph import Graph, Node
from lkml_graph.lineage import BOXES, LIMIT, Arrow
from lkml_graph.report import State, states
from lkml_graph.resolve import Origin

# A field is in its view: it changes with the table of the view, or is deleted with it
BELONGS_TO = "belongs_to"


@dataclass(frozen=True)
class ChangedItem:
    """``state`` is None for the box around a row, and for the missing end of a broken link."""

    node: Node
    state: State | None
    location: Origin | None


@dataclass(frozen=True)
class Changes:
    """The part of one model. ``statuses`` has every object of every model."""

    model: str | None
    models: tuple[str, ...]
    items: tuple[ChangedItem, ...]
    arrows: tuple[Arrow, ...]
    explores: tuple[Node, ...]
    total: int
    statuses: dict[str, str]


def changes(diff: Diff, base: Graph, head: Graph, model: str | None, limit: int = LIMIT) -> Changes:
    found, broken = states(diff), _broken_arrows(diff, head)
    for link in diff.broken:  # also the ones that only display something
        state = found.get(link.source.id, State())
        found[link.source.id] = State(state.change, state.parameters, "broken")
    models = tuple(sorted({_model(key) for key in found}))
    chosen = model if model in models else next(iter(models), None)

    distance = {impact.node.id: len(impact.why) - 1 for impact in diff.impacts}
    inside = [key for key in found if _model(key) == chosen]
    shown = set(sorted(inside, key=lambda key: (distance.get(key, 0), key))[:limit])
    nodes = {**diff.nodes, **{node.id: node for node in head.nodes}}
    missing = {arrow.target for arrow in broken if arrow.source in shown} - shown
    around = {
        parent
        for key in shown | missing
        if nodes[key].kind not in BOXES and (parent := nodes[key].parent)
    }
    places = {change.node.id: change.location for change in diff.changes}

    def item(key: str) -> ChangedItem:
        first = next(iter(nodes[key].locations), None)
        return ChangedItem(nodes[key], found.get(key), places.get(key) or first)

    explores = {c.node.id for c in diff.changes} | {i.node.id for i in diff.impacts}
    in_head = {node.id for node in head.nodes}
    return Changes(
        chosen,
        models,
        tuple(item(key) for key in sorted(shown | missing | around)),
        tuple(_arrows(diff, base, head, broken, shown | missing)),
        tuple(
            nodes[key]
            for key in sorted(explores & in_head)
            if nodes[key].kind == "explore" and _model(key) == chosen
        ),
        len(inside),
        {key: state.word for key, state in sorted(found.items())},
    )


def _broken_arrows(diff: Diff, head: Graph) -> list[Arrow]:
    """From the source of each broken link to the deleted object, or to the name not found."""
    names = {node.id: node.name for node in head.nodes}
    missing = {
        (edge.source, edge.kind, names[edge.target]): edge.target
        for edge in head.edges
        if not edge.resolved
    }
    return [
        Arrow(
            link.source.id,
            link.cause.id if link.cause else missing[link.source.id, link.kind, link.target],
            (link.kind,),
            link.severity == "conditional" or link.kind == "conditional_ref",
            link.severity == RELATED,
            resolved=False,
        )
        for link in diff.broken
    ]


def _arrows(
    diff: Diff, base: Graph, head: Graph, broken: list[Arrow], shown: set[str]
) -> list[Arrow]:
    kinds: dict[tuple[str, str], set[str]] = defaultdict(set)
    for graph in (base, head):
        for edge in graph.edges:
            kinds[edge.source, edge.target].add(edge.kind)
    # A field that inherits a change has no link of its own to its parent
    hops = {
        (there.node, here.node): there.link
        for impact in diff.impacts
        for here, there in zip(impact.why, impact.why[1:])  # noqa: B905
    }
    found: dict[tuple[str, str], Arrow] = {}
    for arrow in diff.arrows:
        ends = (arrow.target, arrow.source)  # as in the graph: the source needs the target
        names = tuple(sorted(kinds.get(ends, ())))
        if not names:
            is_inside = diff.nodes[ends[0]].parent == ends[1] or hops.get(ends) == "table"
            names = (BELONGS_TO,) if is_inside else (hops.get(ends) or "extends",)
        found[ends] = Arrow(*ends, names, arrow.conditional, only_displays=False, resolved=True)
    for link in broken:
        ends, before = (link.source, link.target), found.get((link.source, link.target))
        if before is None or before.resolved:
            found[ends] = link
        else:  # broken in several places
            names = tuple(sorted({*before.kinds, *link.kinds}))
            found[ends] = Arrow(
                *ends,
                names,
                before.conditional and link.conditional,
                before.only_displays and link.only_displays,
                resolved=False,
            )
    return [found[ends] for ends in sorted(found) if shown.issuperset(ends)]


def _model(node_id: str) -> str:
    return node_id.split(".", 1)[0]
