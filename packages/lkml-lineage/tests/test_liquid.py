"""Liquid references. The forms are those on Looker's "Liquid variable reference" page."""

from __future__ import annotations

from pathlib import Path

import pytest

from lkml_lineage.graph import Graph, build_graph
from lkml_lineage.project import load_project

VIEW = """
view: v {{
  dimension: a {{}}
  dimension: b {{}}
  parameter: p {{}}
  filter: f {{}}
  dimension: x {{ {} }}
}}
explore: v {{}}"""


@pytest.fixture
def build(tmp_path: Path):  # type: ignore[no-untyped-def]
    def run(text: str) -> Graph:
        (tmp_path / "m.model.lkml").write_text(text, encoding="utf-8")
        return build_graph(load_project(tmp_path))

    return run


def short(node_id: str) -> str:
    return node_id.removeprefix("model:m.").replace("view:", "").replace("dimension:", "")


def links(graph: Graph, source: str, kind: str = "conditional_ref") -> list[str]:
    found = [e for e in graph.edges if short(e.source) == source and e.kind == kind]
    return [short(e.target) + ("" if e.resolved else "?") for e in found]


def codes(graph: Graph) -> list[tuple[str, int]]:
    return [(d.code, d.line) for d in graph.diagnostics]


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("html: {{ v.a._value }} ;;", ["v.a"]),
        ("html: {{ a._rendered_value }} ;;", ["v.a"]),
        ("html: {{ v.a._model._name }} ;;", ["v.a"]),
        ("sql: {% parameter p %} ;;", ["v.parameter:p"]),
        ("sql: {%- parameter v.p -%} ;;", ["v.parameter:p"]),
        ("sql: {% condition f %} t.c {% endcondition %} ;;", ["v.filter:f"]),
        ("sql: {% date_start f %} {% date_end v.f %} ;;", ["v.filter:f"]),
        ("sql: {% if p._parameter_value == \"'a.b'\" %} 1 {% endif %} ;;", ["v.parameter:p"]),
        ("sql: {% if v.a._in_query or v.b._is_filtered %} 1 {% endif %} ;;", ["v.a", "v.b"]),
        ("sql: {{ v.a._in_query | sql_boolean }} ;;", ["v.a"]),
        ("sql: {% if v._in_query %} 1 {% endif %} ;;", ["v"]),
        ("""label: "{{ _filters['v.a'] | default: 'none' }}" """, ["v.a"]),
        ("""link: { label: "{% if row['v.a'] %} x {% endif %}" url: "/{{ b._value }}" }""", None),
        (
            """action: { label: "x" url: "y" param: { name: "n" value: "{{ v.a._value }}" } }""",
            None,
        ),
        ('description: "{{ v.a._value }}"', ["v.a"]),
        ("html: {% assign t = v.a._value %}{{ t | upcase }} ;;", ["v.a"]),
    ],
)
def test_forms(build, body: str, expected: list[str] | None) -> None:  # type: ignore[no-untyped-def]
    graph = build(VIEW.format(body))
    if expected is None:
        expected = ["v.a"] if body.startswith("action") else ["v.a", "v.b"]
    assert codes(graph) == []
    assert links(graph, "v.x") == expected
    assert links(graph, "v.x", "references") == []


@pytest.mark.parametrize(
    "body",
    [
        "html: {{ value }} {{ rendered_value }} {{ linked_value }} {{ x._value }} ;;",
        "sql: {{ _user_attributes['v.a'] }} {{ _model._name }} {{ _query._query_timezone }} ;;",
        "sql: {% comment %} {{ v.a._value }} {% endcomment %} 1 ;;",
        "html: {% raw %} {{ v.a._value }} {% endraw %} ;;",
        "html: {% if value == 'v.a._value' and true %} {% else %} {% endif %} ;;",
        "html: {% for i in (1..3) %} {{ i }} {% endfor %} ;;",
        "sql: {% incrementcondition %} t.c {% endincrementcondition %} ;;",
    ],
)
def test_no_reference(build, body: str) -> None:  # type: ignore[no-untyped-def]
    graph = build(VIEW.format(body))
    assert codes(graph) == []
    assert links(graph, "v.x") == []


def test_value_means_a_field_called_value(build) -> None:  # type: ignore[no-untyped-def]
    graph = build("""
view: v { dimension: value {} dimension: x { html: {{ value }} ;; } }
explore: v {}""")
    assert links(graph, "v.x") == ["v.value"]
    assert links(graph, "v.value") == []


def test_lookml_reference_inside_an_if(build) -> None:  # type: ignore[no-untyped-def]
    body = "sql: {% if p._parameter_value == 'a' %} ${a} {% else %} ${b} {% endif %} + ${b} ;;"
    graph = build(VIEW.format(body))
    assert links(graph, "v.x") == ["v.a", "v.b", "v.parameter:p"]
    assert links(graph, "v.x", "references") == ["v.b"]
    # A broken one is still broken, because Looker replaces ${} itself
    graph = build(VIEW.format("sql: {% if a._value %} ${gone} {% endif %} ;;"))
    assert codes(graph) == [("LKML-W001", 7)]


def test_missing_field_in_query(build) -> None:  # type: ignore[no-untyped-def]
    # Confirmed in Looker: "Variable not found"
    graph = build(VIEW.format("sql: {% if v.gone._in_query %} 1 {% endif %} ;;"))
    assert codes(graph) == [("LKML-W001", 7)]
    assert [target[-1] for target in links(graph, "v.x")] == ["?"]


@pytest.mark.parametrize(
    "body",
    [
        "html: {{ v.gone._value }} ;;",
        "sql: {% if other.a._in_query %} 1 {% endif %} ;;",
        "sql: {% parameter gone %} ;;",
        "sql: {% if other._in_query %} 1 {% endif %} ;;",
    ],
)
def test_missing_target(build, body: str) -> None:  # type: ignore[no-untyped-def]
    graph = build(VIEW.format(body))
    assert codes(graph) == [("LKML-I001", 7)]
    assert [target[-1] for target in links(graph, "v.x")] == ["?"]


@pytest.mark.parametrize(
    "body",
    [
        "html: {{ something }} ;;",
        "html: {{ v.a }} ;;",
        "sql: {% parameter {{ x }} %} ;;",
        "sql: {% if a._is_filtered %} 1 {% endif %} ;;",
        "sql: {% if a._in_query %} 1 {% endif %} ;;",
        "html: {{ _filters['a'] }} ;;",
    ],
)
def test_form_the_documentation_does_not_describe(build, body: str) -> None:  # type: ignore[no-untyped-def]
    graph = build(VIEW.format(body))
    assert codes(graph) == [("LKML-I001", 7)]
    assert links(graph, "v.x") == []


def test_names_come_from_the_explore(build) -> None:  # type: ignore[no-untyped-def]
    graph = build("""
view: orders { dimension: x { html: {{ buyer.name._value }} ;; } }
view: person { dimension: name {} filter: since {} dimension: id {} }
explore: orders {
  sql_always_where: {% condition buyer.since %} c {% endcondition %} ;;
  join: buyer {
    from: person
    sql_on: {% if buyer._in_query %} ${buyer.id} = 1 {% endif %} ;;
  }
}""")
    assert codes(graph) == []
    assert links(graph, "orders.x") == ["person.name"]
    assert links(graph, "explore:orders") == ["person.filter:since"]
    assert links(graph, "explore:orders.join:buyer") == ["person", "person.id"]


def test_view_level_sql(build) -> None:  # type: ignore[no-untyped-def]
    graph = build("""
view: t { sql_table_name: {% if t.a._in_query %} x {% else %} y {% endif %} ;; dimension: a {} }
view: d {
  derived_table: {
    sql: SELECT {% condition f %} c {% endcondition %}
      {% if d.f._is_filtered %} FROM ${t.SQL_TABLE_NAME} {% endif %} ;;
  }
  filter: f {}
}
explore: t {}
explore: d {}""")
    assert codes(graph) == []
    assert links(graph, "t") == ["t.a"]
    assert links(graph, "d") == ["d.filter:f"]
    (table,) = (n for n in graph.nodes if n.kind == "table")
    assert table.attrs == {"dynamic": True}
    (source,) = (e for e in graph.edges if e.kind == "derives_from" and short(e.source) == "d")
    assert short(source.target) == "t"
    assert source.attrs["conditional"] is True


def test_labels_of_explores_do_not_support_liquid(build) -> None:  # type: ignore[no-untyped-def]
    graph = build('view: v { label: "{{ x }}" } explore: v { label: "{{ x }}" }')
    assert codes(graph) == []
