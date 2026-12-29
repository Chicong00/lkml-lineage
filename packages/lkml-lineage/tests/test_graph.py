"""The graph: nodes, links and the problems found while linking."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from lkml_lineage.cli import main
from lkml_lineage.graph import Edge, Graph, build_graph, only_displays, to_json
from lkml_lineage.project import load_project

SAMPLE = Path(__file__).parent / "fixtures" / "sample_project"
Build = Callable[[str], Graph]


@pytest.fixture
def build(tmp_path: Path) -> Build:
    def run(text: str) -> Graph:
        (tmp_path / "m.model.lkml").write_text(text, encoding="utf-8")
        return build_graph(load_project(tmp_path))

    return run


def short(node_id: str) -> str:
    return node_id.removeprefix("model:m.").replace("view:", "").replace("dimension:", "")


def links(graph: Graph, source: str, kind: str = "references") -> list[str]:
    found = [e for e in graph.edges if short(e.source) == source and e.kind == kind]
    return [short(e.target) + ("" if e.resolved else "?") for e in found]


def link(graph: Graph, source: str, target: str) -> Edge:
    (found,) = (e for e in graph.edges if short(e.source) == source and short(e.target) == target)
    return found


def codes(graph: Graph) -> list[tuple[str, int]]:
    return [(d.code, d.line) for d in graph.diagnostics]


# --- links between fields ---


def test_links_within_a_view(build: Build) -> None:
    graph = build("""
view: v {
  dimension: a { sql: ${TABLE}.a ;; }
  dimension: b { sql: ${a} + ${v.a} + ${a::number} ;; }
  measure: m { type: sum sql: ${b} ;; filters: [a: "1", v.b: "2"] }
  dimension: c { order_by_field: a required_fields: [b] }
  dimension: d { case: { when: { sql: ${a} = 1 ;; label: "x" } else: "y" } }
  dimension_group: g { type: duration intervals: [day] sql_start: ${a} ;; sql_end: ${b} ;; }
}
explore: v {}""")
    assert codes(graph) == []
    assert links(graph, "v.a") == []
    assert links(graph, "v.b") == ["v.a"]
    assert links(graph, "v.measure:m") == ["v.a", "v.b"]
    assert link(graph, "v.measure:m", "v.b").attrs["via"] == ["filters", "sql"]
    assert links(graph, "v.c") == ["v.a", "v.b"]
    assert links(graph, "v.d") == ["v.a"]
    assert links(graph, "v.dimension_group:g") == ["v.a", "v.b"]


def test_dimension_groups(build: Build) -> None:
    graph = build("""
view: v {
  dimension_group: created { type: time timeframes: [raw, date, yesno] sql: ${TABLE}.c ;; }
  dimension_group: since { type: duration intervals: [day] }
  dimension_group: any { type: time }
  dimension: a { sql: ${created_date} ${created_raw} ${created} ${days_since} ${any_week} ;; }
}
explore: v {}""")
    assert codes(graph) == []
    names = ["any_week", "created", "created_date", "created_raw", "days_since"]
    assert links(graph, "v.a") == [f"v.{name}" for name in names]
    assert links(graph, "v.created_date", "derives_from") == ["v.dimension_group:created"]
    generated = [n for n in graph.nodes if n.origin == "generated"]
    assert len(generated) == 3 + 1 + 19  # raw exists too, but is not shown in an explore


def test_raw_without_timeframes(build: Build) -> None:
    graph = build("""view: v {
  dimension_group: created { type: time }
  dimension: a { sql: ${created_raw} ;; }
}
view: own { dimension_group: created { type: time } dimension: created_raw {} }
explore: v {}""")
    assert codes(graph) == []
    assert links(graph, "v.a") == ["v.created_raw"]


def test_group_without_timeframe_is_a_broken_link(build: Build) -> None:
    graph = build("""view: v {
  dimension_group: created { type: time timeframes: [date] }
  dimension: a { sql: ${created} ;; }
}
explore: v {}""")
    assert codes(graph) == [("LKML-W001", 3)]
    assert "timeframe" in graph.diagnostics[0].message
    assert links(graph, "v.a") == ["unresolved:field:v.created?"]


@pytest.mark.parametrize("group", ["type: custom_calendar timeframes: [date] } #", "} #"])
def test_names_the_docs_leave_open_are_not_called_broken(build: Build, group: str) -> None:
    graph = build(f"""view: v {{
  dimension_group: created {{ {group}
  dimension: a {{ sql: ${{created_raw}} ;; }}
}}
explore: v {{}}""")
    assert codes(graph) == [("LKML-I003", 3)]


def test_generated_name_clash(build: Build) -> None:
    graph = build("""view: v {
  dimension_group: created { type: time timeframes: [date] }
  dimension: created_date {}
}""")
    assert codes(graph) == [("LKML-E004", 2)]
    assert len({n.id for n in graph.nodes}) == len(graph.nodes)


# --- one name, two meanings ---

BUYER = """
view: orders { dimension: buyer { sql: ${customer.name} ;; } }
view: person { dimension: name {} }
view: customer { dimension: name {} }
"""


def test_same_answer_in_every_explore_gives_one_link(build: Build) -> None:
    graph = build(
        BUYER
        + "explore: orders { join: customer { from: person } }"
        + "explore: more { view_name: orders join: customer { from: person } }"
    )
    assert links(graph, "orders.buyer") == ["person.name"]
    assert "explores" not in link(graph, "orders.buyer", "person.name").attrs


def test_different_answers_are_labelled_with_their_explores(build: Build) -> None:
    graph = build(
        BUYER
        + "explore: orders { join: customer { from: person } }\n"
        + "explore: web { view_name: orders join: customer {} }\n"
        + "explore: alone { view_name: orders }"
    )
    assert sorted(links(graph, "orders.buyer")) == [
        "customer.name",
        "person.name",
        "unresolved:field:customer.name?",
    ]
    assert link(graph, "orders.buyer", "person.name").attrs["explores"] == ["orders"]
    assert link(graph, "orders.buyer", "customer.name").attrs["explores"] == ["web"]
    assert codes(graph) == [("LKML-W001", 2)]
    assert "alone" in graph.diagnostics[0].message


@pytest.mark.parametrize(
    "fields",
    [
        "fields: [ALL_FIELDS*, -orders.buyer]",
        "fields: [-orders.buyer]",
        "fields: [orders.id]",
        "fields: [orders.basic*]",
        "fields: [ALL_FIELDS*, -orders.risky*]",
    ],
)
def test_excluded_field_is_not_a_broken_link(build: Build, fields: str) -> None:
    graph = build(f"""
view: orders {{
  dimension: id {{}}
  dimension: buyer {{ sql: ${{customer.name}} ;; }}
  set: basic {{ fields: [id] }}
  set: risky {{ fields: [buyer] }}
}}
explore: orders {{ {fields} }}""")
    assert codes(graph) == []
    assert links(graph, "orders.buyer") == []


@pytest.mark.parametrize("fields", ["", "fields: [ALL_FIELDS*]", "fields: [orders.basic*]"])
def test_included_field_is_a_broken_link(build: Build, fields: str) -> None:
    graph = build(f"""
view: orders {{
  dimension: buyer {{ sql: ${{customer.name}} ;; }}
  set: basic {{ fields: [orders.buyer] }}
}}
explore: orders {{ {fields} }}""")
    assert codes(graph) == [("LKML-W001", 3)]


def test_reference_from_a_view_no_explore_uses(build: Build) -> None:
    graph = build(BUYER)
    assert codes(graph) == [("LKML-I004", 2)]
    assert links(graph, "orders.buyer") == []


def test_required_extension_is_not_reported(build: Build) -> None:
    graph = build("""
view: base { extension: required dimension: a { sql: ${added_by_child} ;; } }
view: v { extends: [base] dimension: added_by_child {} }
explore: base { extension: required join: v {} join: gone { sql_on: ${v.a} = ${gone.a} ;; } }
explore: v {}""")
    assert codes(graph) == []
    assert links(graph, "v.a") == ["v.added_by_child"]


def test_inherited_broken_link_is_reported_once(build: Build) -> None:
    graph = build("""view: a { dimension: x { sql: ${gone} ;; } }
view: b { extends: [a] }
explore: a {}
explore: b {}""")
    assert codes(graph) == [("LKML-W001", 1)]


def test_reference_in_a_sql_comment_is_marked(build: Build) -> None:
    graph = build("""view: v {
  dimension: a {}
  dimension: b { sql: 1 -- ${a}
    /* ${gone} */ ;; }
  dimension: c { sql: '--' || ${a} ;; }
}
explore: v {}""")
    assert link(graph, "v.b", "v.a").attrs["in_sql_comment"] is True
    assert "in_sql_comment" not in link(graph, "v.c", "v.a").attrs
    assert codes(graph) == [("LKML-I003", 3)]
    assert links(graph, "v.b") == ["v.a"]


def test_suggestions_can_come_from_another_explore(build: Build) -> None:
    graph = build("""
view: event { dimension: n { suggest_explore: user suggest_dimension: person.name } }
view: person { dimension: name {} }
explore: event {}
explore: user { view_name: person }""")
    assert codes(graph) == []
    assert links(graph, "event.n") == ["person.name"]


# --- views, tables and explores ---


def test_tables(build: Build) -> None:
    graph = build("""
view: named { sql_table_name: `shop.orders` ;; }
view: unnamed {}
view: sql { derived_table: { sql: SELECT * FROM ${named.SQL_TABLE_NAME} ;; } }
view: stored { derived_table: { sql: SELECT 1 ;; persist_for: "1 hour" } }
view: native { derived_table: { explore_source: named {} } }
view: broken { derived_table: { sql: SELECT * FROM ${gone.SQL_TABLE_NAME} ;; } }
explore: named {}""")
    assert links(graph, "named", "derives_from") == ["table:`shop.orders`"]
    assert link(graph, "unnamed", "table:unnamed").attrs == {"implicit": True}
    assert links(graph, "sql", "derives_from") == ["named"]
    assert links(graph, "stored", "derives_from") == []
    assert links(graph, "native", "derives_from") == ["explore:named"]
    assert links(graph, "broken", "derives_from") == ["unresolved:gone?"]
    assert codes(graph) == [("LKML-W001", 7)]
    kinds = {short(n.id): (n.kind, n.attrs.get("derived_table_kind")) for n in graph.nodes}
    assert kinds["stored"] == ("pdt", "sql")
    assert kinds["native"] == ("view", "native")


def test_explore_links(build: Build) -> None:
    graph = build("""
view: a { dimension: id {} dimension: c_id {} dimension: x {} }
view: b { dimension: id { primary_key: yes } }
explore: e {
  from: a
  always_filter: { filters: [x: "1"] }
  sql_always_where: ${e.id} > 0 ;;
  access_filter: { field: b.id user_attribute: u }
  join: b { sql_on: ${e.id} = ${b.id} ;; relationship: one_to_one }
  join: c { from: b foreign_key: c_id required_joins: [b] }
}""")
    assert codes(graph) == []
    assert links(graph, "explore:e", "joins") == ["explore:e.join:b", "explore:e.join:c", "a"]
    assert links(graph, "explore:e") == ["a.id", "a.x", "b.id"]
    assert links(graph, "explore:e.join:b") == ["a.id", "b.id"]
    assert links(graph, "explore:e.join:c", "joins") == ["b"]
    assert links(graph, "explore:e.join:c") == ["explore:e.join:b", "a.c_id", "b.id"]


def test_view_name_and_from_together(build: Build) -> None:
    # From Looker's "advanced extends" page: from is the view, view_name is the name in references
    graph = build("""
view: events { dimension: user_id {} }
view: events_extended { extends: [events] dimension: test_id {} }
view: users { dimension: id {} }
explore: events { view_name: events join: users { sql_on: ${events.user_id} = ${users.id} ;; } }
explore: more {
  extends: [events]
  from: events_extended
  sql_always_where: ${events.test_id} = 1 ;;
}""")
    assert codes(graph) == []
    assert links(graph, "explore:more") == ["events_extended.test_id"]
    assert links(graph, "explore:more.join:users") == ["events_extended.user_id", "users.id"]


def test_missing_view(build: Build) -> None:
    graph = build("""view: a { dimension: id {} }
explore: a {
  join: gone { sql_on: ${a.id} = ${gone.id} ;; }
}""")
    assert codes(graph) == [("LKML-W001", 3)]
    assert links(graph, "explore:a.join:gone", "joins") == ["unresolved:gone?"]


# --- inheritance ---


def test_extends_links_say_what_was_overridden(build: Build) -> None:
    graph = build("""
view: a { dimension: x { sql: 1 ;; label: "A" } dimension: y { sql: 2 ;; } dimension: z {} }
view: b {
  extends: [a]
  dimension: x { label: "B" }
  dimension: y { sql: ${EXTENDED} + 1 ;; }
  dimension: z { sql: 3 ;; }
}
explore: a {}
explore: b {}""")
    assert links(graph, "b", "extends") == ["a"]
    assert link(graph, "b.x", "a.x").attrs == {"overrides": ["label"]}
    assert link(graph, "b.y", "a.y").attrs == {}
    assert link(graph, "b.z", "a.z").attrs == {"overrides": ["sql"]}


def test_node_origin_and_location(build: Build) -> None:
    graph = build("""view: a {
  dimension: x {}
}
view: b { extends: [a] }
view: +a {
  dimension: x { hidden: yes }
}""")
    nodes = {short(n.id): n for n in graph.nodes}
    assert nodes["b.x"].origin == "inherited"
    assert nodes["b.x"].attrs["inherited_from"] == "model:m.view:a.dimension:x"
    assert nodes["a.x"].origin == "defined"
    assert nodes["a.x"].attrs["hidden"] is True
    assert [o.start_line for o in nodes["a.x"].locations] == [2, 6]
    assert [o.start_line for o in nodes["a"].locations] == [1, 5]


# --- output ---


def test_json_is_stable_and_complete() -> None:
    first = to_json(build_graph(load_project(SAMPLE)))
    assert first == to_json(build_graph(load_project(SAMPLE)))
    assert first.endswith("}\n")
    assert str(SAMPLE) not in first
    document = json.loads(first)
    assert document["schema_version"] == 1
    ids = [n["id"] for n in document["nodes"]]
    assert ids == sorted(set(ids))
    for edge in document["edges"]:
        assert {edge["source"], edge["target"]} <= set(ids)
        assert edge["source_location"]["start_line"] >= 1
    assert "model:sales.view:customers.dimension:name" in ids
    assert "model:marketing.view:customers.dimension:campaign" in ids
    assert "model:marketing.view:customers.dimension:name" not in ids


def test_moving_a_view_does_not_change_ids(tmp_path: Path) -> None:
    def ids(name: str) -> list[str]:
        root = tmp_path / name
        root.mkdir()
        (root / "m.model.lkml").write_text(f'include: "{name}.view"\nexplore: v {{}}')
        (root / f"{name}.view.lkml").write_text("view: v { dimension: x {} }")
        return [n.id for n in build_graph(load_project(root)).nodes]

    assert ids("one") == ids("two")


def test_scan_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "graph.json"
    assert main(["scan", "-p", str(SAMPLE), "--out", str(out)]) == 0
    assert out.read_bytes() == to_json(build_graph(load_project(SAMPLE))).encode()
    capsys.readouterr()
    assert main(["scan", "-p", str(SAMPLE), "--out", "-"]) == 0
    assert json.loads(capsys.readouterr().out)["schema_version"] == 1
    assert main(["scan", "-p", str(SAMPLE)]) == 0
    assert "views/suppliers.view.lkml:1: info LKML-I002" in capsys.readouterr().out


def test_scan_exit_codes(tmp_path: Path) -> None:
    assert main(["scan", "-p", str(tmp_path)]) == 3  # no LookML
    (tmp_path / "m.model.lkml").write_text("explore: gone {}")
    assert main(["scan", "-p", str(tmp_path)]) == 0
    assert main(["scan", "-p", str(tmp_path), "--strict"]) == 0  # a warning never fails
    (tmp_path / "m.model.lkml").write_text("explore: gone {")
    assert main(["scan", "-p", str(tmp_path)]) == 0
    assert main(["scan", "-p", str(tmp_path), "--strict"]) == 4


def test_derived_table_sql_is_hashed(build: Build) -> None:
    def sql_hash(sql: str) -> object:
        graph = build(f"view: v {{ derived_table: {{ sql: {sql} ;; }} }}")
        return next(n.attrs["sql_hash"] for n in graph.nodes if n.kind == "view")

    assert sql_hash("SELECT 1") == sql_hash("SELECT\n  1")
    assert sql_hash("SELECT 1") != sql_hash("SELECT 2")


# --- cases where a guess would be easy ---


def test_missing_suggest_explore(build: Build) -> None:
    graph = build("""
view: event { dimension: n { suggest_explore: gone suggest_dimension: event.n } }
explore: event {}""")
    assert codes(graph) == [("LKML-W001", 2)]
    assert links(graph, "event.n") == ["unresolved:explore:gone?"]


def test_unscoped_names_without_a_documented_meaning(build: Build) -> None:
    graph = build("""
view: e { dimension: n { suggest_explore: e suggest_dimension: n } }
explore: e { access_filter: { field: n user_attribute: u } }""")
    assert codes(graph) == [("LKML-I003", 2), ("LKML-I003", 3)]


def test_required_extension_may_name_missing_tables(build: Build) -> None:
    graph = build("""
view: a { extension: required derived_table: { sql: SELECT ${gone.SQL_TABLE_NAME} ;; } }
view: b { extension: required derived_table: { explore_source: gone {} } }""")
    assert codes(graph) == []


def test_missing_table_in_a_sql_comment(build: Build) -> None:
    graph = build("""
view: a { derived_table: { sql: SELECT 1 /* ${gone.SQL_TABLE_NAME} */ ;; } }""")
    assert codes(graph) == [("LKML-I003", 2)]


def test_table_name_and_derived_table(build: Build) -> None:
    graph = build("""
view: both { sql_table_name: t ;; derived_table: { sql: SELECT 1 ;; } }
view: child { extends: [both] }
view: table { sql_table_name: t ;; }
view: derived { extends: [table] derived_table: { sql: SELECT 1 ;; } }
view: grandchild { extends: [derived] }""")
    assert codes(graph) == [("LKML-E006", 2), ("LKML-I003", 5)]


def test_own_name_in_an_excluded_field_is_not_reported(build: Build) -> None:
    graph = build("""
view: o { dimension: id {} dimension: x { sql: ${o.id} ;; } }
view: base {}
explore: base { fields: [ALL_FIELDS*, -buyer.x] join: buyer { from: o } }""")
    assert codes(graph) == []


def test_own_name_when_joined_under_another(build: Build) -> None:
    # Confirmed in Looker: 'Inaccessible view "t_orders" referenced in "t_base.test_3"'
    graph = build("""
view: o { dimension: id {} dimension: x { sql: ${o.id} ;; } }
explore: base { from: o }""")
    assert codes(graph) == [("LKML-W001", 2)]
    assert links(graph, "o.x") == ["unresolved:field:o.id?"]


# --- aggregate tables, queries and always_join ---

SHOP = """view: a {
  dimension: id {}
  dimension_group: made { type: time timeframes: [date, week] }
  measure: n { type: count }
}
view: b { dimension: x {} measure: total { type: sum sql: ${x} ;; } }
datagroup: daily {}
"""


def explore(text: str) -> str:
    return SHOP + "explore: a {\n join: b { sql_on: 1=1 ;; }\n" + text + "\n}"


def test_aggregate_table_links_its_explore_to_the_fields(build: Build) -> None:
    graph = build(
        explore("""  aggregate_table: t {
    query: {
      dimensions: [a.made_date, id]
      measures: [b.total]
      filters: [b.x: "1"]
      sorts: [n: desc]
      timezone: "UTC"
    }
    materialization: {
      datagroup_trigger: daily
      increment_key: "made_week"
      increment_offset: 2
      partition_keys: ["made_date"]
      cluster_keys: ["not_a_field"]
    }
  }""")
    )
    assert codes(graph) == []
    assert links(graph, "explore:a") == [
        *("datagroup:daily", "a.id", "a.made_date", "a.made_week", "a.measure:n"),
        *("b.x", "b.measure:total"),
    ]
    found = link(graph, "explore:a", "b.measure:total")
    assert found.attrs["via"] == ["aggregate_table"]
    assert found.locations[0].start_line == 13  # the line of the names, not of the table
    own = [e for e in graph.edges if short(e.source) == "explore:a" and e.kind == "references"]
    assert all(only_displays(e) for e in own)


def test_aggregate_table_with_a_missing_field_is_broken(build: Build) -> None:
    graph = build(explore("aggregate_table: t { query: { dimensions: [a.gone, c.x, lost] } }"))
    assert codes(graph) == [("LKML-W001", 10)] * 3
    assert all(target.endswith("?") for target in links(graph, "explore:a"))


def test_aggregate_table_of_an_explore_with_another_view(build: Build) -> None:
    names = "aggregate_table: t { query: { dimensions: [id, e.id] } }"
    graph = build(SHOP + f"explore: e {{ from: a {names} }}")
    assert codes(graph) == []
    assert links(graph, "explore:e") == ["a.id"]


def test_sql_in_a_materialization(build: Build) -> None:
    sql = "select max(${a.id}) from ${b.SQL_TABLE_NAME}"
    block = f"aggregate_table: t {{ materialization: {{ sql_trigger_value: {sql} ;; }} }}"
    graph = build(explore(block))
    assert links(graph, "explore:a") == ["b"]
    assert only_displays(link(graph, "explore:a", "b"))
    assert codes(graph) == [("LKML-I003", 10)]


def test_query_links_its_fields(build: Build) -> None:
    graph = build(
        explore("""  query: q {
    dimensions: [a.id, b.x]
    measures: [b.total]
    pivots: [b.x]
    sorts: [a.id: asc]
    filters: [a.made_date: "2024"]
    limit: 10
  }
  query: short { dimensions: [id] }""")
    )
    assert codes(graph) == [("LKML-I003", 18)]  # the documentation only shows names with a view
    assert links(graph, "explore:a") == ["a.id", "a.made_date", "b.x", "b.measure:total"]
    assert link(graph, "explore:a", "a.id").attrs["via"] == ["query"]


def test_always_join(build: Build) -> None:
    graph = build(explore("always_join: [b]"))
    assert codes(graph) == []
    assert links(graph, "explore:a") == ["explore:a.join:b"]
    assert not only_displays(
        next(e for e in graph.edges if e.kind == "references" and "join:b" in e.target)
    )
    graph = build(explore("always_join: [c]"))
    assert codes(graph) == [("LKML-W001", 10)]
    graph = build(SHOP + "explore: a { join: j { from: b } always_join: [b] }")
    assert codes(graph) == [("LKML-I003", 8)]  # the view of a join that has another name
    assert links(graph, "explore:a") == []


def test_child_explore_keeps_the_aggregate_table(build: Build) -> None:
    text = explore("aggregate_table: t { query: { measures: [b.total] } }")
    graph = build(text + "\nexplore: child { extends: [a] }")
    assert links(graph, "explore:child") == ["b.measure:total"]
