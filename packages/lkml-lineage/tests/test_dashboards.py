"""LookML dashboards: reading them, linking them, and what a change does to them."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from lkml_lineage.diff import compare
from lkml_lineage.graph import Graph, build_graph
from lkml_lineage.lineage import lineage, nodes_at
from lkml_lineage.parser import Block, ListParam, Param, parse_text
from lkml_lineage.project import load_project
from lkml_lineage.report import Rows

MODEL = """
include: "*.dashboard"
view: orders {
  sql_table_name: o ;;
  dimension: id { primary_key: yes }
  dimension: status {}
  dimension: region_name { sql: ${regions.name} ;; }
  measure: count { type: count }
}
view: customers { sql_table_name: c ;; dimension: id {} dimension: country {} dimension: region {} }
view: regions { sql_table_name: r ;; dimension: id {} dimension: name {} }
view: other { sql_table_name: x ;; dimension: id {} }
explore: orders {
  join: customers { sql_on: ${orders.id} = ${customers.id} ;; }
  join: regions { sql_on: ${customers.region} = ${regions.id} ;; }
  join: other { sql_on: ${orders.id} = ${other.id} ;; }
}
"""
Build = Callable[..., Graph]


@pytest.fixture
def build(tmp_path: Path) -> Build:
    def run(text: str, model: str = MODEL, **others: str) -> Graph:
        (tmp_path / "m.model.lkml").write_text(model, encoding="utf-8")
        (tmp_path / "d.dashboard.lookml").write_text(text, encoding="utf-8")
        for name, content in others.items():
            (tmp_path / f"{name}.model.lkml").write_text(content, encoding="utf-8")
        return build_graph(load_project(tmp_path))

    return run


def tile(body: str, before: str = "") -> str:
    lines = "\n".join(f"    {line}" for line in body.strip().splitlines())
    return f"- dashboard: d\n{before}  elements:\n  - name: t\n{lines}\n"


def uses(graph: Graph, source: str = "dashboard:d.tile:t", kind: str = "references") -> list[str]:
    return [
        e.target.replace("model:m.", "") + ("" if e.resolved else "?")
        for e in graph.edges
        if e.source == f"model:m.{source}" and e.kind == kind
    ]


def problems(graph: Graph) -> list[tuple[str, int]]:
    return [(d.code, d.line) for d in graph.diagnostics if d.file == "d.dashboard.lookml"]


# --- reading ---


def test_yaml_becomes_blocks_with_lines() -> None:
    text = (
        "- dashboard: d\n  title: T\n  elements:\n  - name: a b\n    fields: [x.y,\n      x.z]\n"
        "    note: |\n      one\n      two\n    listen:\n      My Filter: x.y\n  - type: text\n"
    )
    (found,) = parse_text(text, "d.dashboard.lookml").items
    first = Block(
        "tile",
        "a b",
        (
            Param("name", "a b", 4, 4),
            ListParam("fields", ("x.y", "x.z"), (), 5, 6),
            Param("note", "one\ntwo\n", 7, 9),
            Block("listen", None, (Param("My Filter", "x.y", 11, 11),), 10, 11),
        ),
        4,
        11,
    )
    second = Block("tile", "#2", (Param("type", "text", 12, 12),), 12, 12)
    assert found == Block("dashboard", "d", (Param("title", "T", 2, 2), first, second), 1, 12)


@pytest.mark.parametrize(
    ("text", "line"),
    [
        ("dashboard: d\n", 1),
        ("- title: d\n", 1),
        ("- dashboard: d\n  title: 'x\n", 2),
        ("- dashboard: d\n  a: 1\n  a: 2\n", 3),
        ("- dashboard: d\n  a: &x {b: 1}\n  c: *x\n", 3),
        ("- dashboard: d\n  a: *missing\n", 2),
        ("- dashboard: d\n\ttitle: x\n", 2),
        ("- dashboard: d\n---\n- dashboard: e\n", 2),
        ("- dashboard: " + "[" * 5000, 1),
    ],
)
def test_unreadable_yaml_is_one_problem(text: str, line: int) -> None:
    found = parse_text(text, "d.dashboard.lookml")
    assert not found.items
    assert [d.code for d in found.diagnostics] == ["LKML-E001"]
    assert found.diagnostics[0].line >= line


def test_empty_file_and_tags_run_nothing() -> None:
    assert parse_text("# nothing\n", "d.dashboard.lookml").items == ()
    text = "- dashboard: !!python/object/apply:os.system ['false']\n"
    assert parse_text(text, "d.dashboard.lookml").diagnostics


# --- links ---


def test_every_parameter_with_fields(build: Build) -> None:
    graph = build(
        tile(
            """
explore: orders
fields: [orders.count, custom, calc]
sorts: [orders.status desc 0, calc]
filters: {customers.country: x, custom: "1"}
hidden_fields: [calc]
listen: {Where: customers.region}
dynamic_fields:
- measure: custom
  based_on: orders.id
- table_calculation: calc
  expression: ${orders.region_name} + ${custom} / ${orders.count:total}
""",
            "  filters:\n  - name: Where\n    type: field_filter\n    explore: orders\n"
            "    field: customers.region\n",
        )
    )
    assert uses(graph) == [
        "dashboard:d.dashboard_filter:Where",
        "explore:orders",
        "explore:orders.join:customers",
        "explore:orders.join:regions",
        "view:customers.dimension:country",
        "view:customers.dimension:region",
        "view:orders.dimension:id",
        "view:orders.dimension:region_name",
        "view:orders.dimension:status",
        "view:orders.measure:count",
    ]
    assert uses(graph, "dashboard:d.dashboard_filter:Where") == [
        "explore:orders",
        "view:customers.dimension:region",
    ]
    assert not graph.diagnostics


def test_used_joins_follow_code(build: Build) -> None:
    graph = build(tile("explore: orders\nfields: [regions.name]"))
    joins = [name for name in uses(graph) if "join:" in name]
    assert joins == ["explore:orders.join:customers", "explore:orders.join:regions"]


def test_merged_queries_and_other_models(build: Build) -> None:
    other = "view: v { sql_table_name: v ;; dimension: id {} }\nexplore: v {}\n"
    graph = build(
        tile(
            """
merged_queries:
- explore: orders
  fields: [orders.id]
- model: n
  explore: v
  fields: [v.id]
  join_fields:
  - {field_name: v.id, source_field_name: orders.id}
  - {field_name: v.nope, source_field_name: orders.id}
"""
        ),
        n=other,
    )
    assert uses(graph) == [
        "explore:orders",
        "view:orders.dimension:id",
        "model:n.explore:v",
        "model:n.view:v.dimension:id",
    ]
    assert problems(graph) == [("LKML-I003", 12)]


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ("explore: orders\nfields: [orders.nope]", "LKML-W001"),
        ("explore: nope\nfields: [orders.id]", "LKML-W001"),
        ("model: nope\nexplore: orders", "LKML-I001"),
        ('model: "@{name}"\nexplore: orders', "LKML-I001"),
        ("fields: [orders.id]", "LKML-I003"),
        ("explore: orders\nfields: [id]", "LKML-I003"),
        ("explore: orders\nlisten: {Nope: orders.id}", "LKML-I003"),
        ("explore: orders\nhidden_pivots: {x: {is_entire_pivot_hidden: true}}", "LKML-I003"),
    ],
)
def test_what_cannot_be_linked_is_reported(build: Build, body: str, code: str) -> None:
    assert [found for found, _ in problems(build(tile(body)))] == [code]


def test_empty_hidden_pivots_say_nothing(build: Build) -> None:
    assert not problems(build(tile("explore: orders\nhidden_pivots: {}")))


def test_extends(build: Build) -> None:
    text = (
        "- dashboard: base\n  extension: required\n  filters:\n  - name: F\n  elements:\n"
        "  - name: a\n    explore: orders\n    fields: [orders.id, orders.nope]\n"
        "  - name: b\n    explore: orders\n    fields: [orders.id]\n"
        "- dashboard: child\n  extends: base\n  filters:\n  - name: G\n  elements:\n"
        "  - name: b\n    fields: [orders.status]\n    listen: {F: orders.id}\n"
    )
    graph = build(text)
    assert uses(graph, "dashboard:child", "extends") == ["dashboard:base"]
    assert uses(graph, "dashboard:child.tile:a", "extends") == ["dashboard:base.tile:a"]
    assert "view:orders.dimension:status" in uses(graph, "dashboard:child.tile:b")
    assert "dashboard:child.dashboard_filter:F" in uses(graph, "dashboard:child.tile:b")
    # a filter of both, a tile of both, and the broken field in the copy but not in the template
    assert sorted(problems(graph)) == [("LKML-I003", 15), ("LKML-I003", 17), ("LKML-W001", 8)]


def test_not_included_and_missing_parent(build: Build) -> None:
    graph = build("- dashboard: d\n  extends: nope\n")
    assert problems(graph) == [("LKML-W002", 2)]
    graph = build("- dashboard: d\n", MODEL.replace('include: "*.dashboard"', ""))
    assert problems(graph) == [("LKML-I002", 1)]


# --- lineage and changes ---

TWO = (
    "- dashboard: d\n  elements:\n"
    "  - name: plain\n    explore: orders\n    fields: [orders.status]\n"
    "  - name: joined\n    explore: orders\n    fields: [customers.country, orders.count]\n"
)


def test_lineage(build: Build) -> None:
    graph = build(TWO)
    (node,) = nodes_at(graph, "d.dashboard.lookml", 5)
    assert node.id == "model:m.dashboard:d.tile:plain"
    found = lineage(graph, "model:m.view:orders.dimension:status", 2, 2)
    assert [i.node.name for i in found.items if i.used_by] == ["plain"]
    (box,) = (i for i in found.items if i.node.kind == "dashboard")
    assert box.hidden == 1
    whole = lineage(graph, "model:m.explore:orders", 1, 1)
    assert "model:m.dashboard:d" in {i.node.id for i in whole.items if i.used_by}


def changed(build: Build, model: str, text: str = TWO, before: str = TWO) -> Rows:
    old = build(before)
    return Rows(compare(old, build(text, model)))


def test_a_changed_field_affects_its_tiles(build: Build) -> None:
    rows = changed(build, MODEL.replace("status {}", "status { sql: UPPER(x) ;; }"))
    assert [(r.path[-1], r.status) for r in rows.affected] == [("tile d.plain", "affected")]
    assert rows.dashboards == ["d"]


def test_a_deleted_field_breaks_its_tiles(build: Build) -> None:
    rows = changed(build, MODEL.replace("dimension: status {}", ""))
    assert [(r.name, r.status) for r in rows.broken] == [("tile d.plain", "orders.status")]


def test_a_join_only_matters_to_tiles_that_use_it(build: Build) -> None:
    rows = changed(build, MODEL.replace("join: customers {", "join: customers { type: inner"))
    tiles = [(r.path[-1], r.status) for r in rows.affected if r.path[-1].startswith("tile")]
    assert tiles == [("tile d.joined", "affected")]


def test_an_explore_filter_affects_all_its_tiles(build: Build) -> None:
    new = MODEL.replace("explore: orders {", "explore: orders { sql_always_where: 1=1 ;;")
    rows = changed(build, new)
    assert {r.path[-1] for r in rows.affected} == {"tile d.joined", "tile d.plain"}


def test_changes_of_a_tile(build: Build) -> None:
    new = TWO.replace("[orders.status]", "[orders.id]").replace(
        "name: joined", "name: joined\n    width: 9"
    )
    rows = changed(build, MODEL, new)
    assert [(r.name, r.status) for r in rows.changed] == [("tile d.plain", "modified: fields")]
    rows = changed(build, MODEL, "- dashboard: d\n")
    assert [r.status for r in rows.changed] == ["deleted", "deleted"]


def test_a_filter_default_affects_tiles_that_listen(build: Build) -> None:
    text = tile(
        "explore: orders\nfields: [orders.id]\nlisten: {F: orders.id}",
        "  filters:\n  - name: F\n    type: field_filter\n    explore: orders\n"
        "    field: orders.status\n    default_value: a\n",
    )
    rows = changed(build, MODEL, text.replace("value: a", "value: b"), text)
    assert [(r.name, r.status) for r in rows.changed] == [
        ("dashboard filter d.F", "modified: default_value")
    ]
    assert [r.path[-1] for r in rows.affected] == ["tile d.t"]
    # the field of a filter only chooses what it suggests
    rows = changed(build, MODEL.replace("status {}", "status { sql: 1 ;; }"), text, text)
    assert not rows.affected
