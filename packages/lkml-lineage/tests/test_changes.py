"""The panel and the pull request text have to show the same objects."""

from __future__ import annotations

from pathlib import Path

from lkml_lineage.changes import changes
from lkml_lineage.diff import RELATED, compare
from lkml_lineage.graph import Graph, build_graph
from lkml_lineage.project import load_project

BASE = """
view: base_view {
  sql_table_name: a ;;
  dimension: id {}
  dimension: x { sql: ${id} ;; }
}
view: child { extends: [base_view] measure: m { type: sum sql: ${x} ;; } }
view: gone { dimension: g {} }
view: reads { dimension: r { sql: ${gone.g} ;; } set: s { fields: [gone.g] } }
explore: child { join: reads {} join: gone {} }
"""
HEAD = (
    BASE.replace("sql: ${id} ;;", "sql: ${id} + 1 ;;")
    .replace("view: gone { dimension: g {} }\n", "")
    .replace("sql_table_name: a", "sql_table_name: b")
)


def graph(folder: Path, text: str) -> Graph:
    folder.mkdir()
    (folder / "m.model.lkml").write_text(text)
    return build_graph(load_project(folder))


def test_everything_is_shown_and_every_arrow_has_a_kind(tmp_path: Path) -> None:
    base, head = graph(tmp_path / "base", BASE), graph(tmp_path / "head", HEAD)
    diff = compare(base, head)
    found = changes(diff, base, head, None)
    shown = {item.node.id for item in found.items if item.state}
    assert {i.node.id for i in diff.impacts if i.severity != RELATED} <= shown
    assert {c.node.id for c in diff.changes if c.part_of is None} <= shown
    assert {link.source.id for link in diff.broken} <= shown
    ends = {end for a in found.arrows for end in (a.source, a.target)}
    assert ends <= {item.node.id for item in found.items}
    kinds = {(a.source.split(".", 1)[1], a.target.split(".", 1)[1]): a.kinds for a in found.arrows}
    assert kinds["view:base_view.dimension:id", "view:base_view"] == ("belongs_to",)
    child, parent = "view:child.dimension:x", "view:base_view.dimension:x"
    assert kinds[child, parent] == ("extends",)
    assert "references" in kinds["view:reads.dimension:r", "view:gone.dimension:g"]


def test_the_nearest_are_kept(tmp_path: Path) -> None:
    base, head = graph(tmp_path / "base", BASE), graph(tmp_path / "head", HEAD)
    found = changes(compare(base, head), base, head, "model:m", limit=2)
    assert len([i for i in found.items if i.state]) <= 3 < found.total == len(found.statuses)
