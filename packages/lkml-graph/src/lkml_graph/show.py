"""Print what one object uses and what uses it (docs/designs/commands.md)."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import asdict
from typing import Any

from lkml_graph import __version__
from lkml_graph.graph import Graph, Node
from lkml_graph.lineage import Arrow, Lineage, search
from lkml_graph.model import printable
from lkml_graph.report import Labels, place

SHOW_VERSION = 1
SUGGESTIONS = 12


class UnclearNameError(Exception):
    """The name fits no object, or several."""


def find(graph: Graph, name: str, model: str | None) -> Node:
    """The object with this name, as ``diff`` writes it: ``orders.amount``, ``explore orders``.

    The kind can be left out when only one object fits, and the id is a name too.
    """
    nodes = [n for n in graph.nodes if n.kind != "unresolved" and (not model or _in(n, model))]
    label = Labels({node.id: node for node in graph.nodes})
    found = [n for n in nodes if name in (n.id, label.short(n))] or [
        n for n in nodes if name in _other_names(n, label)
    ]
    if len(found) == 1:
        return found[0]
    if not found:
        close = [n for n, _ in search(graph, name) if not model or _in(n, model)]
        names = dict.fromkeys(label.short(node) for node in close)
        where = f" in model '{model}'" if model else ""
        raise UnclearNameError(
            _list(f"There is no object called '{name}'{where}.", "Similar names:", names)
        )
    names = dict.fromkeys(
        label.short(n) + ("" if n.kind == "table" else f" (model {_model(n)})") for n in found
    )
    hint = "Add its kind, or --model:"
    raise UnclearNameError(_list(f"{len(found)} objects are called '{name}'.", hint, names))


def _other_names(node: Node, label: Labels) -> tuple[str, str]:
    kind = node.kind.replace("_", " ")
    short = label.short(node).removeprefix("view " if node.kind == "pdt" else f"{kind} ")
    return short, f"{kind} {short}"


def _list(problem: str, hint: str, names: Iterable[str]) -> str:
    shown = list(names)
    if not shown:
        return printable(problem)
    lines = [f"  {name}" for name in shown[:SUGGESTIONS]]
    if len(shown) > SUGGESTIONS:
        lines.append(f"  and {len(shown) - SUGGESTIONS} more")
    return "\n".join(map(printable, [f"{problem} {hint}", *lines]))


def to_text(graph: Graph, found: Lineage) -> str:
    return "\n".join(map(printable, _lines(graph, found))) + "\n"


def _lines(graph: Graph, found: Lineage) -> Iterator[str]:
    label, focus = _labels(graph, found), found.focus
    details = f" ({kind})" if (kind := focus.attrs.get("type")) else ""
    name = label(focus.id)
    kind = focus.kind.replace("_", " ")
    title = name if name.startswith(f"{kind} ") else f"{kind} {name}"
    yield f"{title}{details}{_where(focus)}"
    arrows = {(arrow.source, arrow.target): arrow for arrow in found.arrows}
    shown = {item.node.id: item.node for item in found.items}
    for heading, before, forward in (
        ("Uses", found.uses, True),
        ("Used by", found.used_by, False),
    ):
        yield ""
        after: dict[str, list[str]] = defaultdict(list)
        for key, previous in before.items():
            if key in shown:
                after[previous].append(key)
        yield f"{heading}:" if after else f"{heading}: nothing"
        waiting = [(key, 1) for key in sorted(after[focus.id], key=label, reverse=True)]
        while waiting:
            key, depth = waiting.pop()
            ends = (before[key], key) if forward else (key, before[key])
            line = label(key).removeprefix("unresolved ")
            yield f"{'  ' * depth}{line}{_link(arrows[ends])}{_where(shown[key])}"
            waiting += [(k, depth + 1) for k in sorted(after[key], key=label, reverse=True)]
    if found.explores:
        names = {node.id: node.name for node in graph.nodes}
        yield from ("", f"Explores: {', '.join(names[key] for key in found.explores)}")
    listed = len((found.uses.keys() | found.used_by.keys()) & shown.keys())
    if listed < found.total:
        yield from ("", f"The nearest {listed} of {found.total} objects. --format json has all.")


def _link(arrow: Arrow) -> str:
    """What the link is, unless it is a plain reference."""
    words = [k.replace("_", " ") for k in arrow.kinds if k not in ("references", "conditional_ref")]
    if arrow.conditional:
        words.append("conditional")
    if arrow.only_displays:
        words.append("cannot change a value")
    if not arrow.resolved:
        words.append("not found")
    return f"  {', '.join(words)}" if words else ""


def _where(node: Node) -> str:
    return f"  [{place(node.locations[0])}]" if node.locations else ""


def _labels(graph: Graph, found: Lineage) -> Labels:
    """The model is only named when what is shown is from several."""
    nodes = {node.id: node for node in graph.nodes}
    shown = {item.node.id for item in found.items}
    parents = {nodes[key].parent or key for key in shown}
    models = {node.id for node in graph.nodes if node.kind == "model"}
    return Labels({key: nodes[key] for key in shown | parents | models})


def to_json(graph: Graph, found: Lineage) -> str:
    label = _labels(graph, found)
    nodes = {item.node.id: item.node for item in found.items}

    def describe(key: str, before: str | None = None) -> dict[str, Any]:
        node = nodes[key]
        origin = next(iter(node.locations), None)
        described: dict[str, Any] = {
            "id": key,
            "kind": node.kind,
            "name": label(key).removeprefix("unresolved "),
            "source_location": origin
            and {"file": origin.file, "start_line": origin.start_line, "end_line": origin.end_line},
        }
        return described if before is None else {**described, "through": before}

    document = {
        "show_version": SHOW_VERSION,
        "tool_version": __version__,
        "object": describe(found.focus.id),
        "uses": [describe(key, found.uses[key]) for key in sorted(found.uses)],
        "used_by": [describe(key, found.used_by[key]) for key in sorted(found.used_by)],
        "links": [asdict(arrow) for arrow in found.arrows],
        "explores": found.explores,
    }
    return json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _in(node: Node, model: str) -> bool:
    return node.id.startswith("table:") or _model(node) == model


def _model(node: Node) -> str:
    return node.id.split(".", 1)[0].removeprefix("model:")
