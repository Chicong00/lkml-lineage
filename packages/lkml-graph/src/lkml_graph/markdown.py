"""Write a comparison as Markdown for a GitHub pull request (docs/designs/diff.md section 5).

People see the graph, and AI reviewers read the same names, files and lines as text.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from urllib.parse import quote

from lkml_graph.diff import BROKEN, Diff
from lkml_graph.model import printable
from lkml_graph.report import Row, Rows, place, states
from lkml_graph.resolve import Origin

MAX_BOXES = 30
_FOLD_FROM = 10
_COLORS = {
    "added": "fill:#d1e7dd,stroke:#0f5132,color:#000",
    "modified": "fill:#fff3cd,stroke:#b58100,color:#000",
    "deleted": "fill:#e2e3e5,stroke:#6c757d,color:#000,stroke-dasharray:4",
    "broken": "fill:#f8d7da,stroke:#b02a37,color:#000,stroke-width:3px",
}


@dataclass(frozen=True)
class Links:
    """Links to the code. ``address`` is None when the repository is not on GitHub."""

    address: str | None
    base: str
    head: str

    def code(self, origin: Origin | None, *, deleted: bool = False) -> str:
        text = place(origin)
        if origin is None or self.address is None or origin.file.startswith("//"):
            return _cell(text)
        commit = self.base if deleted else self.head
        lines = f"#L{origin.start_line}"
        if origin.end_line > origin.start_line:
            lines += f"-L{origin.end_line}"
        return f"[{_cell(text)}]({self.address.format(commit=commit)}{quote(origin.file)}{lines})"


def to_markdown(diff: Diff, names: tuple[str, str], links: Links, unreadable: list[str]) -> str:
    """``names`` are what the user calls the two versions."""
    return "\n".join(_parts(diff, names, links, unreadable)) + "\n"


def _parts(
    diff: Diff, names: tuple[str, str], links: Links, unreadable: list[str]
) -> Iterator[str]:
    rows = Rows(diff)
    base, head = names
    yield from ("### LookML lineage", "")
    yield f"{_code(base)} ({links.base[:7]}) → {_code(head)} ({links.head[:7]}): {rows.summary}"
    for file in unreadable:
        yield from ("", f"**Incomplete:** {_code(file)} cannot be read.")
    if diff.arrows:
        yield from ("", *_graph(diff, rows))
    if rows.changed:
        yield from ("", "**Changed**", "", "| Object | Change | Code |", "|---|---|---|")
        by_file = sorted(rows.changed, key=lambda r: r.location.file if r.location else "")
        for row in by_file:
            code = links.code(row.location, deleted=row.status.startswith("deleted"))
            yield f"| {_code(row.name)} | {_cell(row.status)} | {code} |"
    if rows.broken:
        yield from ("", "**Broken links**", "", "| Object | Missing | Code |", "|---|---|---|")
        for row in rows.broken:
            yield f"| {_code(row.name)} | {_code(row.status)} | {links.code(row.location)} |"
    if rows.affected:
        yield from ("", *_affected(rows.affected, links))
    if rows.explores:
        yield from ("", f"**Explores:** {', '.join(_code(name) for name in rows.explores)}")
    if rows.dashboards:
        yield from ("", f"**Dashboards:** {', '.join(_code(name) for name in rows.dashboards)}")
    yield from ("", "<sub>Looks and user-defined dashboards are not included.</sub>")


def _affected(rows: list[Row], links: Links) -> Iterator[str]:
    fold = len(rows) > _FOLD_FROM
    if fold:
        yield from ("<details>", f"<summary><b>Affected ({len(rows)})</b></summary>")
    else:
        yield "**Affected**"
    yield from ("", "| Path | Code |", "|---|---|")
    for row in rows:
        status = "" if row.status == "affected" else f" ({row.status})"
        path = " → ".join(_code(name) for name in row.path)
        yield f"| {path}{status} | {links.code(row.location)} |"
    if fold:
        yield from ("", "</details>")


# --- the graph ---


@dataclass
class _Box:
    group: str  # the view or explore it is in
    text: str
    status: str


def _graph(diff: Diff, rows: Rows) -> Iterator[str]:
    boxes = _boxes(diff, rows)
    arrows: dict[tuple[str, str], bool] = {}
    for arrow in diff.arrows:
        ends = rows.label(arrow.source), rows.label(arrow.target)
        arrows[ends] = arrows.get(ends, True) and arrow.conditional
    note = ""
    collapsed = len(boxes) > MAX_BOXES
    if collapsed:
        boxes, arrows = _collapse(boxes, arrows)
        note = " One box for each view."
        if len(boxes) > MAX_BOXES:
            note = f" One box for each view, {MAX_BOXES} of {len(boxes)} shown."
            order = [*_COLORS, "affected"]
            order.sort(key=lambda status: status != "broken")
            kept = sorted(boxes, key=lambda name: (order.index(boxes[name].status), name))
            boxes = {name: boxes[name] for name in sorted(kept[:MAX_BOXES])}
    yield f"Arrows go from a change to what uses it. Dashed: conditional.{note}"
    yield from ("", "```mermaid", "flowchart LR")
    yield from _draw(boxes, arrows, collapsed)
    yield "```"


def _draw(
    boxes: dict[str, _Box], arrows: dict[tuple[str, str], bool], collapsed: bool
) -> Iterator[str]:
    ids = {name: f"n{i}" for i, name in enumerate(boxes, 1)}
    groups: dict[str, list[str]] = defaultdict(list)
    for name, box in boxes.items():
        groups[box.group].append(f'{ids[name]}["{box.text}"]')
    for i, (group, found) in enumerate(groups.items(), 1):
        if collapsed:
            yield from (f"  {line}" for line in found)
        else:
            yield f'  subgraph g{i}["{_escape(group)}"]'
            yield from (f"    {line}" for line in found)
            yield "  end"
    for (source, target), conditional in sorted(arrows.items()):
        if source in ids and target in ids and source != target:
            yield f"  {ids[source]} {'-.->' if conditional else '-->'} {ids[target]}"
    for status, color in _COLORS.items():
        members = [ids[name] for name, box in boxes.items() if box.status == status]
        if members:
            yield f"  classDef {status} {color}"
            yield f"  class {','.join(members)} {status}"


def _boxes(diff: Diff, rows: Rows) -> dict[str, _Box]:
    """Changed, broken and affected objects. ``rows`` has the names."""
    found = states(diff)
    boxes: dict[str, _Box] = {}
    for node_id in sorted(found, key=lambda i: (rows.label(i), i)):
        node, state = diff.nodes[node_id], found[node_id]
        parent = diff.nodes.get(node.parent or "")
        name = node.name
        if parent is None or parent.kind == "model":
            group = rows.label(node_id)
        else:
            group = rows.label(parent.id)
            name = f"join {name}" if node.kind == "join" else name
        status = state.word if state.change or state.severity == BROKEN else "affected"
        words = [_change(state.parameters, state.change)] if state.change else []
        if state.severity == BROKEN:
            words.append(BROKEN)
        text = _escape(name) + (f"<br/>{_escape(', '.join(words))}" if words else "")
        box = _Box(group.removeprefix("view "), text, status)
        boxes.setdefault(rows.label(node_id), box)
    return dict(sorted(boxes.items(), key=lambda item: (item[1].group, item[0])))


def _change(parameters: tuple[str, ...], status: str) -> str:
    return f"{status}: {', '.join(parameters)}" if parameters else status


def _collapse(
    boxes: dict[str, _Box], arrows: dict[tuple[str, str], bool]
) -> tuple[dict[str, _Box], dict[tuple[str, str], bool]]:
    counts: dict[str, Counter[str]] = defaultdict(Counter)
    for box in boxes.values():
        counts[box.group][box.status] += 1
    views: dict[str, _Box] = {}
    for group, found in counts.items():
        details = ", ".join(f"{count} {status}" for status, count in sorted(found.items()))
        order = ("broken", "modified", "deleted", "added", "affected")
        strongest = next(status for status in order if found[status])
        views[group] = _Box(group, f"{_escape(group)}<br/>{details}", strongest)
    joined: dict[tuple[str, str], bool] = {}
    for (source, target), conditional in arrows.items():
        ends = boxes[source].group, boxes[target].group
        joined[ends] = joined.get(ends, True) and conditional
    return views, joined


# --- text that cannot break the Markdown ---


def _code(text: str) -> str:
    return f"`{_cell(text.replace('`', chr(39)), code=True)}`"


def _cell(text: str, *, code: bool = False) -> str:
    text = printable(" ".join(text.split())).replace("|", "\\|")
    return text if code else re.sub(r"([\\`*_\[\]<>])(?!\|)", r"\\\1", text)


def _escape(text: str) -> str:
    """Mermaid reads these characters as its own, but not as a number."""
    # A number for a control character would be turned back into it, so it is made visible first
    return re.sub(r"[^\w .,:()\-+]", lambda match: f"#{ord(match[0])};", printable(text))
