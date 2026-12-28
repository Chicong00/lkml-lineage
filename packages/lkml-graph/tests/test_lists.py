"""Sets, drill fields, native derived tables and datagroups."""

from __future__ import annotations

import pytest
from test_graph import Build, build, codes, link, links  # noqa: F401


def test_drill_fields_and_sets(build: Build) -> None:  # noqa: F811
    graph = build("""
view: v {
  drill_fields: [detail*]
  dimension: id { drill_fields: [id, a] }
  dimension: a {}
  dimension_group: made { type: time timeframes: [date] drill_fields: [a] }
  measure: n { type: count drill_fields: [detail*, a, w.b, w.more*] }
  set: detail { fields: [id, made_date, w.b] }
  set: small { fields: [detail*, -id] }
}
view: w { dimension: b {} set: more { fields: [b] } }
explore: v { join: w {} }""")
    assert codes(graph) == []
    assert links(graph, "v") == ["v.set:detail"]
    assert links(graph, "v.id") == ["v.a"]
    assert links(graph, "v.dimension_group:made") == ["v.a"]
    assert links(graph, "v.measure:n") == ["v.a", "v.set:detail", "w.b", "w.set:more"]
    assert links(graph, "v.set:detail") == ["v.id", "v.made_date", "w.b"]
    assert links(graph, "v.set:small") == ["v.id", "v.set:detail"]
    assert link(graph, "v.set:small", "v.id").attrs == {"excluded": True, "via": ["fields"]}
    assert link(graph, "v.measure:n", "v.set:detail").attrs == {"via": ["drill_fields"]}


def test_broken_names_in_lists(build: Build) -> None:  # noqa: F811
    graph = build("""
view: v {
  dimension_group: made { type: time }
  measure: n { drill_fields: [gone,
    gone_set*,
    made,
    w.b] }
  set: s { fields: [gone,
    w.b,
    ALL_FIELDS*] }
}
explore: v {}""")
    # A parameter starts on its first line; one message for each name
    assert codes(graph) == [("LKML-W001", 4)] * 4 + [("LKML-I003", 8)] + [("LKML-W001", 8)] * 2
    assert "there is no set 'gone_set'" in "".join(d.message for d in graph.diagnostics)


def test_a_set_only_needs_a_join_where_it_is_used(build: Build) -> None:  # noqa: F811
    graph = build("""
view: v { set: s { fields: [w.b] } }
view: w { dimension: b {} }
explore: with { from: v join: w {} }
explore: without { from: v }""")
    assert codes(graph) == []
    assert link(graph, "v.set:s", "w.b").attrs["explores"] == ["with"]


def test_inherited_set(build: Build) -> None:  # noqa: F811
    graph = build("""
view: a { dimension: x {} dimension: y {} set: s { fields: [x] } set: t { fields: [x] } }
view: b { extends: [a] set: s { fields: [y] } }""")
    nodes = {n.id.removeprefix("model:m.view:"): n for n in graph.nodes}
    assert nodes["b.set:s"].origin == "defined"
    assert nodes["b.set:t"].origin == "inherited"
    assert links(graph, "b.set:t", "extends") == ["a.set:t"]
    assert links(graph, "b.set:s") == ["b.y"]
    assert link(graph, "b.set:s", "a.set:s").attrs["overrides"] == ["fields"]


def test_fields_of_explores_and_joins(build: Build) -> None:  # noqa: F811
    graph = build("""
view: v { dimension: a {} dimension: b {} set: s { fields: [a] } }
view: w { dimension: c {} dimension: d {} set: t { fields: [c] } }
explore: e {
  from: v
  fields: [ALL_FIELDS*, e.s*, -e.b, w*]
  join: w { fields: [t*, d, w.c] }
}""")
    assert codes(graph) == []
    assert links(graph, "explore:e") == ["v.b", "v.set:s", "w"]
    assert link(graph, "explore:e", "v.b").attrs["excluded"] is True
    assert links(graph, "explore:e.join:w") == ["w.c", "w.d", "w.set:t"]


@pytest.mark.parametrize(
    ("fields", "code"),
    [
        ("a", "LKML-I003"),
        ("v.gone", "LKML-W001"),
        ("v.gone*", "LKML-W001"),
        ("gone*", "LKML-W001"),
        ("w.c", "LKML-W001"),
    ],
)
def test_broken_name_in_the_fields_of_an_explore(
    build: Build,  # noqa: F811
    fields: str,
    code: str,
) -> None:
    graph = build(f"""
view: v {{ dimension: a {{}} }}
view: w {{ dimension: c {{}} }}
explore: v {{
  fields: [{fields}] }}""")
    assert codes(graph) == [(code, 5)]


def test_a_join_only_lists_its_own_fields(build: Build) -> None:  # noqa: F811
    graph = build("""
view: v { dimension: a {} }
view: w { dimension: c {} }
explore: v { join: w {
  fields: [v.a] } }""")
    assert codes(graph) == [("LKML-W001", 5)]


@pytest.mark.parametrize(
    ("explore", "join", "expected"),
    [
        ("", "", 1),
        ("", "fields: []", 0),  # leaves out every field of the join
        ("fields: [v*]", "", 0),
        ("fields: [w*]", "", 1),
        ("fields: [ALL_FIELDS*, -w*]", "", 0),
    ],
)
def test_which_fields_are_checked(
    build: Build,  # noqa: F811
    explore: str,
    join: str,
    expected: int,
) -> None:
    graph = build(f"""
view: v {{ dimension: a {{}} }}
view: w {{ dimension: c {{ sql: ${{other.x}} ;; }} }}
explore: v {{ {explore} join: w {{ {join} }} }}""")
    assert len(codes(graph)) == expected


def test_native_derived_table(build: Build) -> None:  # noqa: F811
    graph = build("""
view: o { dimension: id {} dimension: day {} dimension: state {} measure: n {} }
view: u { dimension: city {} dimension: age {} }
view: facts {
  derived_table: {
    explore_source: o {
      column: id {}
      column: town { field: u.city }
      derived_column: r { sql: RANK() OVER (ORDER BY town) ;; }
      filters: [o.day: "7 days"]
      dev_filters: [o.state: "x"]
      sorts: [o.n: desc]
      expression_custom_filter: ${u.age} > 1 ;;
      bind_filters: { to_field: o.day from_field: facts.when }
    }
  }
  filter: when {}
}
explore: o { join: u {} }
explore: facts {}""")
    assert codes(graph) == []
    assert links(graph, "facts", "derives_from") == ["explore:o"]
    assert links(graph, "facts") == ["o.day", "o.id", "o.state", "o.measure:n", "u.age", "u.city"]
    assert links(graph, "facts", "conditional_ref") == ["facts.filter:when"]
    assert link(graph, "facts", "o.day").attrs == {"via": ["bind_filters", "filters"]}


@pytest.mark.parametrize(
    ("item", "code"),
    [
        ("column: gone {}", "LKML-W001"),
        ("column: x { field: gone.id }", "LKML-W001"),
        ("column: x { field: id }", "LKML-I003"),
        ('filters: [o.gone: "1"]', "LKML-W001"),
        ("derived_column: x { sql: ${id} ;; }", "LKML-I003"),
    ],
)
def test_broken_name_in_a_native_derived_table(build: Build, item: str, code: str) -> None:  # noqa: F811
    graph = build(f"""
view: o {{ dimension: id {{}} }}
view: facts {{ derived_table: {{ explore_source: o {{
  {item} }} }} }}
explore: o {{}}""")
    assert codes(graph) == [(code, 4)]


def test_column_without_a_field_in_a_renamed_explore(build: Build) -> None:  # noqa: F811
    # The docs say <explore_name>.<field_name>, but that is not the name of this explore's view
    graph = build("""
view: o { dimension: id {} }
view: facts { derived_table: { explore_source: e {
  column: id {}
  column: x { field: e.id } } }
  dimension: id {}
  dimension: x {}
}
explore: e { view_name: o }""")
    assert codes(graph) == [("LKML-I003", 4), ("LKML-I003", 5)]
    assert links(graph, "facts.id") == links(graph, "facts.x") == []


def test_datagroups(build: Build) -> None:  # noqa: F811
    graph = build("""
datagroup: daily { label: "Daily" sql_trigger: SELECT 1 ;; max_cache_age: "1 hour" }
datagroup: hourly { interval_trigger: "1 hour" }
persist_with: daily
view: v { derived_table: { sql: SELECT 1 ;; datagroup_trigger: hourly } }
explore: v { persist_with: hourly }""")
    assert codes(graph) == []
    daily = next(n for n in graph.nodes if n.id == "model:m.datagroup:daily")
    assert (daily.kind, daily.locations[0].start_line) == ("datagroup", 2)
    assert daily.attrs["max_cache_age"] == "1 hour"
    assert "sql_hash" in daily.attrs
    assert [e.target for e in graph.edges if e.source == "model:m" and e.kind == "references"] == [
        "model:m.datagroup:daily"
    ]
    assert links(graph, "v") == ["datagroup:hourly"]
    assert links(graph, "explore:v") == ["datagroup:hourly"]


def test_broken_datagroups(build: Build) -> None:  # noqa: F811
    graph = build("""
datagroup: a {}
datagroup: a {}
persist_with: gone
persist_with: a
view: v { derived_table: { sql: SELECT 1 ;; datagroup_trigger: gone } }
explore: v { persist_with: gone }""")
    assert codes(graph) == [
        ("LKML-E003", 3),
        ("LKML-W001", 4),
        ("LKML-I003", 5),
        ("LKML-W001", 6),
        ("LKML-W001", 7),
    ]


@pytest.mark.parametrize(
    ("setting", "kind"),
    [
        ("datagroup_trigger: d", "pdt"),
        ('interval_trigger: "1 hour"', "pdt"),
        ('persist_for: "1 hour"', "pdt"),
        ("sql_trigger_value: SELECT 1 ;;", "pdt"),
        ("", "view"),
    ],
)
def test_what_makes_a_derived_table_persistent(build: Build, setting: str, kind: str) -> None:  # noqa: F811
    graph = build(
        f"datagroup: d {{}} view: v {{ derived_table: {{ sql: SELECT 1 ;; {setting} }} }}"
    )
    assert next(n.kind for n in graph.nodes if n.name == "v") == kind


def test_create_process(build: Build) -> None:  # noqa: F811
    graph = build("""
view: a {}
view: b {}
view: v { derived_table: { persist_for: "1 hour" create_process: {
  sql_step: CREATE TABLE x AS SELECT * FROM ${a.SQL_TABLE_NAME} ;;
  sql_step: INSERT INTO x SELECT * FROM ${b.SQL_TABLE_NAME} ;; } } }""")
    assert codes(graph) == []
    assert links(graph, "v", "derives_from") == ["a", "b"]


# --- fields that read a column of a native derived table ---

ORDERS = """
view: o { dimension: id {} dimension: day {} measure: n {} measure: total {} }
explore: o {}
"""


def test_fields_read_the_columns_of_a_native_derived_table(build: Build) -> None:  # noqa: F811
    graph = build(f"""{ORDERS}
view: facts {{
  derived_table: {{ explore_source: o {{
    column: id {{}}
    column: amount {{ field: o.total }}
    column: made {{ field: o.day }}
    derived_column: place {{ sql: RANK() OVER (ORDER BY amount, 'made') -- made
    ;; }}
  }} }}
  dimension: id {{}}
  dimension: money {{ sql: ${{TABLE}}.amount * 2 ;; }}
  dimension: quoted {{ sql: ${{TABLE}}."amount" ;; }}
  dimension: place {{ type: number }}
  dimension: old {{ sql: 1 -- ${{TABLE}}.amount ;; }}
  dimension: size {{ case: {{ when: {{ sql: ${{TABLE}}.amount > 1 ;; label: "x" }} }} }}
  dimension: maybe {{ sql: {{% if facts.money._in_query %}} ${{TABLE}}.amount {{% endif %}} ;; }}
  dimension_group: made {{ type: time timeframes: [date] sql: ${{TABLE}}.made ;; }}
  measure: amount {{ type: sum }}
  measure: count {{ type: count }}
  filter: made {{}}
}}
explore: facts {{}}""")
    assert codes(graph) == []
    assert links(graph, "facts.id") == ["o.id"]
    for name in ("money", "quoted", "place", "size", "measure:amount"):
        assert links(graph, f"facts.{name}") == ["o.measure:total"], name
    assert link(graph, "facts.money", "o.measure:total").attrs == {"via": ["column"]}
    assert links(graph, "facts.old") == []
    assert "o.measure:total" in links(graph, "facts.maybe", "conditional_ref")
    assert links(graph, "facts.dimension_group:made") == ["o.day"]
    assert links(graph, "facts.measure:count") == links(graph, "facts.filter:made") == []


@pytest.mark.parametrize(
    "field",
    [
        "dimension: x { sql: ${TABLE}.gone ;; }",
        "dimension: x { sql: ${TABLE}.ID ;; }",  # whether case matters depends on the database
        "dimension: gone {}",
        "dimension_group: id { type: time timeframes: [date] }",
    ],
)
def test_column_that_cannot_be_linked(build: Build, field: str) -> None:  # noqa: F811
    graph = build(f"""{ORDERS}
view: facts {{ derived_table: {{ explore_source: o {{ column: id {{}} }} }}
  {field}
}}""")
    assert codes(graph) == [("LKML-I003", 6)]


def test_derived_column_from_another_derived_column(build: Build) -> None:  # noqa: F811
    graph = build(f"""{ORDERS}
view: facts {{ derived_table: {{ explore_source: o {{ column: id {{}}
  derived_column: a {{ sql: id + 1 ;; }}
  derived_column: b {{ sql: a + id ;; }} }} }}
  dimension: b {{}}
}}""")
    assert codes(graph) == [("LKML-I003", 7)]
    assert links(graph, "facts.b") == ["o.id"]


def test_broken_column_reaches_the_field(build: Build) -> None:  # noqa: F811
    graph = build(f"""{ORDERS}
view: facts {{ derived_table: {{ explore_source: o {{
  column: x {{ field: o.gone }} }} }}
  dimension: x {{}}
}}""")
    assert codes(graph) == [("LKML-W001", 6)]
    assert links(graph, "facts.x") == ["unresolved:field:o.gone?"]


def test_inherited_fields_read_the_columns_of_the_child(build: Build) -> None:  # noqa: F811
    graph = build(f"""{ORDERS}
view: base {{ extension: required dimension: x {{}} dimension: y {{ sql: ${{TABLE}}.y ;; }} }}
view: facts {{ extends: [base] derived_table: {{ explore_source: o {{
  column: x {{ field: o.id }} column: y {{ field: o.n }} }} }} }}""")
    assert codes(graph) == []
    assert links(graph, "facts.x") == ["o.id"]
    assert links(graph, "facts.y") == ["o.measure:n"]
    assert links(graph, "base.x") == []


def test_only_native_derived_tables_have_known_columns(build: Build) -> None:  # noqa: F811
    graph = build("""
view: a { dimension: x {} dimension: y { sql: ${TABLE}.z ;; } }
view: b { derived_table: { sql: SELECT 1 ;; } dimension: x {} }
view: c { derived_table: { explore_source: gone { column: x {} } } dimension: q {} }""")
    assert codes(graph) == [("LKML-W001", 4)]


def test_period_over_period_measure(build: Build) -> None:  # noqa: F811
    graph = build("""
view: o {
  dimension_group: created { type: time timeframes: [month] }
  measure: n { type: count }
  measure: before { type: period_over_period based_on: n based_on_time: o.created_month }
}
explore: o {}""")
    assert codes(graph) == []
    assert links(graph, "o.measure:before") == ["o.created_month", "o.measure:n"]


def test_template_can_get_its_columns_from_a_child(build: Build) -> None:  # noqa: F811
    graph = build(f"""{ORDERS}
view: base {{ extension: required dimension: day {{}}
  derived_table: {{ explore_source: o {{ column: id {{}} }} }} }}
view: facts {{ extends: [base] derived_table: {{ explore_source: o {{ column: day {{}} }} }} }}""")
    assert [c for c in codes(graph) if c[0] != "LKML-I003"] == []
    assert links(graph, "facts.day") == ["o.day"]
    assert not any("exactly this name" in d.message for d in graph.diagnostics)
