from __future__ import annotations

from pathlib import Path

import pytest

from lkml_lineage.graph import Graph, build_graph
from lkml_lineage.lineage import Lineage, lineage, nodes_at
from lkml_lineage.project import load_project

ORDERS = """view: orders {
  sql_table_name: shop.orders ;;
  dimension: id { primary_key: yes }
  dimension: customer_id {}
  dimension: amount {
    type: number
  }
  dimension_group: created {
    type: time
    timeframes: [date]
  }
  measure: total {
    type: sum
    sql: ${amount} ;;
    drill_fields: [detail*]
  }
  measure: double {
    type: number
    sql: ${total} * 2 ;;
  }
  set: detail { fields: [id] }
}
"""
CUSTOMERS = """view: customers {
  dimension: id { primary_key: yes }
  measure: spend { type: number sql: ${orders.total} ;; }
}
view: vip { extends: [customers] }
"""
MODEL = """include: "*.view"
explore: orders {
  join: customers {
    sql_on: ${orders.customer_id} = ${customers.id} ;;
  }
}
explore: people { from: customers }
"""


def project(root: Path, **files: str) -> Graph:
    written = {"orders.view": ORDERS, "customers.view": CUSTOMERS, "shop.model": MODEL, **files}
    for name, text in written.items():
        (root / f"{name}.lkml").write_text(text)
    return build_graph(load_project(root))


def at(graph: Graph, file: str, line: int) -> list[str]:
    return [node.id for node in nodes_at(graph, file, line)]


def uses(found: Lineage) -> set[str]:
    return {i.node.id.split(".", 1)[-1] for i in found.items if i.uses}


def used_by(found: Lineage) -> set[str]:
    return {i.node.id.split(".", 1)[-1] for i in found.items if i.used_by}


def test_innermost_block_at_the_line(tmp_path: Path) -> None:
    graph = project(tmp_path)
    assert at(graph, "orders.view.lkml", 6) == ["model:shop.view:orders.dimension:amount"]
    assert at(graph, "orders.view.lkml", 3) == ["model:shop.view:orders.dimension:id"]
    assert at(graph, "orders.view.lkml", 2) == ["model:shop.view:orders"]
    assert at(graph, "shop.model.lkml", 4) == ["model:shop.explore:orders.join:customers"]


def test_a_timeframe_is_found_at_its_group(tmp_path: Path) -> None:
    graph = project(tmp_path)
    assert at(graph, "orders.view.lkml", 10) == ["model:shop.view:orders.dimension_group:created"]


def test_inherited_fields_are_not_at_the_line_of_their_parent(tmp_path: Path) -> None:
    graph = project(tmp_path)
    assert at(graph, "customers.view.lkml", 2) == ["model:shop.view:customers.dimension:id"]
    assert at(graph, "customers.view.lkml", 5) == ["model:shop.view:vip"]


def test_a_block_on_one_line_gives_the_view_and_not_a_guess_between_its_fields(
    tmp_path: Path,
) -> None:
    text = "view: one { dimension: a {} dimension: b {} }\n"
    graph = project(tmp_path, **{"one.view": text})
    assert at(graph, "one.view.lkml", 1) == ["model:shop.view:one"]


def test_outside_a_block_only_a_model_file_has_an_object(tmp_path: Path) -> None:
    graph = project(tmp_path)
    assert at(graph, "shop.model.lkml", 1) == ["model:shop"]
    assert at(graph, "orders.view.lkml", 99) == []


def test_a_view_in_two_models_gives_both(tmp_path: Path) -> None:
    graph = project(tmp_path, **{"ops.model": 'include: "orders.view"\n'})
    assert at(graph, "orders.view.lkml", 1) == ["model:ops.view:orders", "model:shop.view:orders"]


def test_lineage_of_a_refinement_is_the_lineage_of_the_view(tmp_path: Path) -> None:
    graph = project(tmp_path, **{"more.view": 'view: +orders {\n  label: "x"\n}\n'})
    assert at(graph, "more.view.lkml", 2) == ["model:shop.view:orders"]


def test_field_uses_and_is_used_by(tmp_path: Path) -> None:
    found = lineage(project(tmp_path), "model:shop.view:orders.measure:total", None, None)
    assert found.level == "fields"
    assert {"view:orders.dimension:amount"} <= uses(found)
    assert used_by(found) == {
        "view:orders.measure:double",
        "view:customers.measure:spend",
        "view:vip.measure:spend",
    }


def test_a_link_that_only_displays_is_shown_but_not_followed(tmp_path: Path) -> None:
    graph = project(tmp_path)
    found = lineage(graph, "model:shop.view:orders.measure:total", None, None)
    assert "view:orders.set:detail" in uses(found)
    assert "view:orders.dimension:id" not in uses(found)
    drill = next(a for a in found.arrows if a.target.endswith("set:detail"))
    assert drill.only_displays


def test_depth(tmp_path: Path) -> None:
    graph = project(tmp_path)
    amount = "model:shop.view:orders.dimension:amount"
    assert used_by(lineage(graph, amount, 0, 1)) == {"view:orders.measure:total"}
    assert used_by(lineage(graph, amount, 0, 0)) == set()
    assert "view:orders.measure:double" in used_by(lineage(graph, amount, 0, 2))


def test_field_in_a_join_condition_shows_the_join_and_its_explore(tmp_path: Path) -> None:
    graph = project(tmp_path)
    found = lineage(graph, "model:shop.view:orders.dimension:customer_id", None, None)
    assert "explore:orders.join:customers" in used_by(found)
    boxes = {i.node.id for i in found.items if not i.uses and not i.used_by}
    assert "model:shop.explore:orders" in boxes  # the box around the join


def test_field_names_the_explores_of_its_view(tmp_path: Path) -> None:
    graph = project(tmp_path)
    found = lineage(graph, "model:shop.view:customers.dimension:id", None, None)
    assert found.explores == ("model:shop.explore:orders", "model:shop.explore:people")


def test_view_level_joins_fields_into_their_views(tmp_path: Path) -> None:
    found = lineage(project(tmp_path), "model:shop.view:orders", None, None)
    assert found.level == "objects"
    assert uses(found) == {"orders"}
    assert used_by(found) == {
        "view:customers",
        "view:vip",
        "explore:orders",
        "explore:people",
    }
    assert all(i.node.kind != "measure" for i in found.items)
    pairs = {(a.source, a.target): a for a in found.arrows}
    arrow = pairs["model:shop.explore:orders", "model:shop.view:orders"]
    assert arrow.kinds == ("joins", "references")


def test_model_uses_its_explores(tmp_path: Path) -> None:
    found = lineage(project(tmp_path), "model:shop", 1, None)
    assert uses(found) == {"explore:orders", "explore:people"}
    assert {a.kinds for a in found.arrows} == {("contains",)}
    assert {"view:orders", "view:customers"} <= uses(lineage(project(tmp_path), "model:shop", 2, 0))


def test_a_view_is_not_used_by_its_model(tmp_path: Path) -> None:
    found = lineage(project(tmp_path), "model:shop.view:vip", None, None)
    assert used_by(found) == set()


def test_circular_links_end(tmp_path: Path) -> None:
    text = (
        "view: a { dimension: x { sql: ${b.y} ;; } dimension: z {} }\n"
        "view: b { dimension: y { sql: ${a.z} ;; } }\n"
    )
    model = MODEL + "explore: a { join: b { sql_on: 1=1 ;; } }\n"
    graph = project(tmp_path, **{"ab.view": text, "shop.model": model})
    found = lineage(graph, "model:shop.view:a", None, None)
    assert "view:b" in uses(found) & used_by(found)


def test_broken_link_is_shown(tmp_path: Path) -> None:
    text = "view: bad { dimension: x { sql: ${nope} ;; } }\n"
    found = lineage(
        project(tmp_path, **{"bad.view": text}), "model:shop.view:bad.dimension:x", None, None
    )
    assert [a.resolved for a in found.arrows] == [False]


def test_the_nearest_objects_are_kept_when_there_are_too_many(tmp_path: Path) -> None:
    amount = "model:shop.view:orders.dimension:amount"
    found = lineage(project(tmp_path), amount, None, None, limit=2)
    shown = {i.node.id for i in found.items if i.uses or i.used_by}
    assert shown == {"model:shop.view:orders.measure:total"} | (shown - {amount})
    assert len(shown) == 2
    assert found.total == 4


def test_other_fields_of_a_view_are_counted_and_can_be_opened(tmp_path: Path) -> None:
    graph = project(tmp_path)
    view = "model:shop.view:orders"
    double, total = f"{view}.measure:double", f"{view}.measure:total"
    # id, customer_id, amount and created; a timeframe and a set are not counted
    closed = lineage(graph, double, 1, 1)
    assert {i.node.id: i.hidden for i in closed.items if i.hidden} == {view: 4}
    opened = lineage(graph, double, 1, 1, opened={view})
    assert not any(i.hidden for i in opened.items)
    others = {i.node.name for i in opened.items if not (i.uses or i.used_by)}
    assert others == {"orders", "double", "id", "customer_id", "amount", "created"}
    assert opened.total == closed.total
    amount = f"{view}.dimension:amount"
    assert (total, amount) in {(a.source, a.target) for a in opened.arrows}


def test_fields_of_a_view_are_shown_without_links_among_boxes(tmp_path: Path) -> None:
    graph = project(tmp_path)
    view = "model:shop.view:orders"
    closed, opened = lineage(graph, view, 1, 1), lineage(graph, view, 1, 1, opened={view})
    assert next(i.hidden for i in closed.items if i.node.id == view) == 6
    assert len(opened.items) == len(closed.items) + 6
    assert opened.arrows == closed.arrows


def test_a_view_that_is_not_shown_is_not_opened(tmp_path: Path) -> None:
    graph = project(tmp_path)
    amount = "model:shop.view:orders.dimension:amount"
    other = {"model:shop.view:vip"}
    assert lineage(graph, amount, 1, 1, opened=other) == lineage(graph, amount, 1, 1)


LISTS = """view: v {
  dimension: a {}
  dimension: b {}
  dimension_group: at { type: time timeframes: [date] }
  set: s { fields: [a] }
}
"""


@pytest.mark.parametrize(
    ("explores", "offering"),
    [
        ("explore: v { fields: [ALL_FIELDS*, -v.b] }", []),
        ("explore: v { fields: [v.a] }", []),
        ("explore: v { fields: [v.s*] }", []),
        ("explore: v {} explore: w { from: v fields: [w.a] }", ["v"]),
        ("explore: v { fields: [ALL_FIELDS*, -v.b] join: w { from: v sql_on: 1=1 ;; } }", ["v"]),
    ],
)
def test_an_explore_that_leaves_a_field_out_does_not_use_it(
    tmp_path: Path, explores: str, offering: list[str]
) -> None:
    model = f'include: "*.view"\n{explores}\n'
    graph = project(tmp_path, **{"shop.model": model, "v.view": LISTS})
    found = lineage(graph, "model:shop.view:v.dimension:b", None, None)
    assert found.explores == tuple(f"model:shop.explore:{name}" for name in offering)
    assert used_by(found) == set()


def test_a_dimension_group_is_offered_through_its_timeframes(tmp_path: Path) -> None:
    model = 'include: "*.view"\nexplore: v { fields: [v.at_date] }\n'
    graph = project(tmp_path, **{"shop.model": model, "v.view": LISTS})
    for field in ("dimension_group:at", "dimension:at_date"):
        found = lineage(graph, f"model:shop.view:v.{field}", None, None)
        assert found.explores == ("model:shop.explore:v",)
