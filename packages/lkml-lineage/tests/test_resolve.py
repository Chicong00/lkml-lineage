"""Extends and refinements. Expected results follow the examples in Looker's documentation."""

from __future__ import annotations

from pathlib import Path

import pytest

from lkml_lineage.project import load_project
from lkml_lineage.resolve import (
    Resolved,
    ResolvedBlock,
    ResolvedModel,
    ResolvedObject,
    resolve_model,
)

SAMPLE = Path(__file__).parent / "fixtures" / "sample_project"


@pytest.fixture
def resolve(tmp_path: Path):  # type: ignore[no-untyped-def]
    def run(text: str = "", **files: str) -> ResolvedModel:
        (tmp_path / "m.model.lkml").write_text(text, encoding="utf-8")
        for name, content in files.items():
            (tmp_path / f"{name}.lkml").write_text(content, encoding="utf-8")
        project = load_project(tmp_path)
        assert project.diagnostics == ()
        return resolve_model(project, project.models[0])

    return run


def text(item: Resolved) -> str:
    """Compact form: ``key=value`` for parameters, ``key:name(...)`` for blocks."""
    if isinstance(item, ResolvedBlock):
        name = f":{item.name}" if item.name else ""
        return f"{item.key}{name}({' '.join(text(i) for i in item.items)})"
    if hasattr(item, "value"):
        return f"{item.key}={item.value}"
    entries = [*item.values, *(f"{p.key}:{p.value}" for p in item.pairs)]
    return f"{item.key}=[{','.join(entries)}]"


def show(target: ResolvedObject) -> list[str]:
    return [text(item) for item in target.items]


def codes(model: ResolvedModel) -> list[tuple[str, str, int]]:
    return [(d.code, d.file, d.line) for d in model.diagnostics]


def test_sample_project_resolves_per_model() -> None:
    project = load_project(SAMPLE)
    marketing, sales = (resolve_model(project, m) for m in project.models)
    assert marketing.diagnostics == sales.diagnostics == ()

    def fields(target: ResolvedObject) -> list[str | None]:
        return [i.name for i in target.items if isinstance(i, ResolvedBlock)]

    ids = ["created", "id", "customer_id", "baker_id", "seller_id", "amount", "revenue"]
    assert fields(sales.views["orders"]) == ids
    assert fields(marketing.views["orders"]) == [*ids, "average_order"]
    assert fields(sales.views["customers"]) == ["created", "id", "name"]
    assert fields(marketing.views["customers"]) == ["id", "campaign"]


def test_child_wins_per_parameter(resolve) -> None:  # type: ignore[no-untyped-def]
    model = resolve("""
view: user {
  suggestions: yes
  dimension: name { sql: ${TABLE}.name ;; }
  dimension: status { sql: ${TABLE}.status ;; type: number }
}
view: user_with_age {
  extends: [user]
  suggestions: no
  dimension: age { type: number }
  dimension: status { type: string }
}
""")
    assert show(model.views["user_with_age"]) == [
        "suggestions=no",
        "dimension:name(sql=${TABLE}.name)",
        "dimension:status(sql=${TABLE}.status type=string)",
        "dimension:age(type=number)",
    ]
    assert show(model.views["user"])[0] == "suggestions=yes"
    assert [p.name for p in model.views["user_with_age"].parents] == ["user"]


def test_origins_say_where_each_value_was_written(resolve) -> None:  # type: ignore[no-untyped-def]
    model = resolve("""view: a {
  dimension: x { type: string sql: 1 ;; }
}
view: b {
  extends: [a]
  dimension: x { type: number }
}
view: +a {
  dimension: x { label: "X" }
}""")
    x = model.views["b"].items[0]
    assert isinstance(x, ResolvedBlock)
    assert [(o.owner, o.start_line) for o in x.origins] == [("a", 2), ("a", 9), ("b", 6)]
    found = {i.key: [(o.owner, o.file, o.start_line) for o in i.origins] for i in x.items}
    file = "m.model.lkml"
    assert found == {
        "type": [("b", file, 6)],
        "sql": [("a", file, 2)],
        "label": [("a", file, 9)],
    }


def test_last_parent_wins_and_chains_follow_the_most_derived(resolve) -> None:  # type: ignore[no-untyped-def]
    model = resolve("""
view: a { label: "a" view_label: "a" }
view: b { label: "b" }
view: both { extends: [a, b] }
view: chain { extends: b2 }
view: b2 { extends: a label: "b2" }
""")
    assert show(model.views["both"]) == ["label=b", "view_label=a"]
    assert show(model.views["chain"]) == ["label=b2", "view_label=a"]


def test_additive_parameters_keep_both(resolve) -> None:  # type: ignore[no-untyped-def]
    model = resolve("""
view: a {
  dimension: d { link: { label: "1" } html: a ;; }
  measure: m { type: count filters: [x: "1"] drill_fields: [x] }
  parameter: p { allowed_value: { value: "1" } }
  derived_table: { sql: a ;; }
}
view: b {
  extends: [a]
  dimension: d { link: { label: "2" } html: b ;; }
  measure: m { filters: [y: "2"] drill_fields: [y] }
  parameter: p { allowed_value: { value: "2" } }
  derived_table: { sql: b ;; }
}
""")
    assert show(model.views["b"]) == [
        "dimension:d(link(label=1) html=b link(label=2))",
        "measure:m(type=count filters=[x:1] drill_fields=[y] filters=[y:2])",
        "parameter:p(allowed_value(value=1) allowed_value(value=2))",
        "derived_table(sql=b)",
    ]
    assert codes(model) == []


def test_shared_ancestor_does_not_duplicate_additive_values(resolve) -> None:  # type: ignore[no-untyped-def]
    model = resolve("""
view: base { dimension: d { link: { label: "1" } } }
view: a { extends: [base] }
view: b { extends: [base] }
view: c { extends: [a, b] }
""")
    assert show(model.views["c"]) == ["dimension:d(link(label=1))"]


def test_extended_keywords(resolve) -> None:  # type: ignore[no-untyped-def]
    model = resolve("""
view: fish {
  set: animals { fields: [goldfish, guppy] }
  dimension: d { sql: ${TABLE}.full ;; }
}
view: pets {
  extends: fish
  set: animals { fields: [dog, cat, EXTENDED*] }
  dimension: d { sql: LEFT(${EXTENDED}, 50) ;; }
}
""")
    pets = model.views["pets"]
    assert show(pets) == [
        "set:animals(fields=[dog,cat,goldfish,guppy])",
        "dimension:d(sql=LEFT(${TABLE}.full, 50))",
    ]
    d = pets.items[1]
    assert isinstance(d, ResolvedBlock)
    assert [o.owner for o in d.items[0].origins] == ["fish", "pets"]
    assert codes(model) == []


def test_extended_without_a_parent_value_is_reported(resolve) -> None:  # type: ignore[no-untyped-def]
    model = resolve("view: a {\n dimension: d {\n  sql: ${EXTENDED} ;;\n }\n}")
    assert codes(model) == [("LKML-W002", "m.model.lkml", 3)]


def test_explores_add_joins(resolve) -> None:  # type: ignore[no-untyped-def]
    model = resolve("""
explore: base { view_name: aircraft label: "A" join: types { relationship: many_to_one } }
explore: more { extends: [base] label: "B" join: engines {} }
""")
    assert show(model.explores["more"]) == [
        "view_name=aircraft",
        "label=B",
        "join:types(relationship=many_to_one)",
        "join:engines()",
    ]


def test_refinement_order_from_the_docs(resolve) -> None:  # type: ignore[no-untyped-def]
    text_ = """
explore: orders_base { label: "Orders Base" view_name: orders extension: required }
explore: users_base { label: "Users Base" view_name: users extension: required }
explore: orders { %s extends: [orders_base] }
explore: +orders { %s extends: [users_base] }
"""
    for own, refined, expected in [
        ("", "", "Users Base"),
        ('label: "Orders"', "", "Orders"),
        ('label: "Orders"', 'label: "Orders Refined"', "Orders Refined"),
    ]:
        orders = resolve(text_ % (own, refined)).explores["orders"]
        assert show(orders) == [f"label={expected}", "view_name=users"]
        assert [p.name for p in orders.parents] == ["orders_base", "users_base"]
        assert not orders.extension_required
    assert resolve(text_ % ("", "")).explores["users_base"].extension_required


def test_child_gets_refinements_written_below_it(resolve) -> None:  # type: ignore[no-untyped-def]
    # Confirmed in Looker, see docs/designs/lookml-rules.md section 3
    model = resolve("""
view: t_base {}
view: +t_base { dimension: refined_before {} }
view: t_child { extends: [t_base] }
view: +t_base { dimension: refined_after {} }
""")
    expected = ["dimension:refined_before()", "dimension:refined_after()"]
    assert show(model.views["t_child"]) == expected


def test_refinements_apply_in_include_order(resolve) -> None:  # type: ignore[no-untyped-def]
    files = {
        "base": 'view: v { label: "0" }',
        "a": 'view: +v { label: "a" }',
        "z": 'view: +v { label: "z" }\nview: +v { label: "z2" }',
    }
    includes = 'include: "base"\ninclude: "z"\ninclude: "a"'
    assert show(resolve(includes, **files).views["v"]) == ["label=a"]
    includes = 'include: "base"\ninclude: "a"\ninclude: "z"'
    model = resolve(includes, **files)
    assert show(model.views["v"]) == ["label=z2"]
    assert codes(model) == []


def test_unclear_refinement_order_is_reported(resolve) -> None:  # type: ignore[no-untyped-def]
    files = {"base": "view: v {}", "r1": "view: +v {}", "r2": "view: +v {}"}
    model = resolve('include: "base"\ninclude: "/r*"', **files)
    assert codes(model) == [("LKML-W007", "r1.lkml", 1), ("LKML-W007", "r2.lkml", 1)]
    # One file of refinements has a clear order, even when a wildcard found it
    assert codes(resolve('include: "/*"', **{**files, "r2": ""})) == []


def test_refinement_after_final(resolve) -> None:  # type: ignore[no-untyped-def]
    model = resolve('view: v {}\nview: +v { final: yes }\nview: +v { label: "x" }')
    assert codes(model) == [("LKML-E005", "m.model.lkml", 3)]
    assert show(model.views["v"]) == ["label=x"]


def test_missing_targets(resolve) -> None:  # type: ignore[no-untyped-def]
    model = resolve("view: v {\n  extends: [gone]\n  dimension: d {}\n}\nview: +nothing {}")
    assert codes(model) == [("LKML-W002", "m.model.lkml", 2), ("LKML-W003", "m.model.lkml", 5)]
    assert show(model.views["v"]) == ["dimension:d()"]
    assert model.views["v"].parents == ()
    assert "nothing" not in model.views


def test_view_and_explore_names_are_separate(resolve) -> None:  # type: ignore[no-untyped-def]
    model = resolve("explore: a {}\nview: b { extends: [a] }")
    assert codes(model) == [("LKML-W002", "m.model.lkml", 2)]


@pytest.mark.parametrize(
    "views",
    [
        "view: a { extends: [a] dimension: x {} }",
        "view: a { extends: [b] dimension: x {} }\nview: b { extends: [a] }",
        "view: a { extends: [b] dimension: x {} }\nview: b { extends: [c] }"
        "\nview: c { extends: [a] }",
    ],
)
def test_extends_cycle_is_reported_once(resolve, views: str) -> None:  # type: ignore[no-untyped-def]
    model = resolve(views)
    assert [d.code for d in model.diagnostics] == ["LKML-W004"]
    assert "dimension:x()" in show(model.views["a"])


def test_same_name_twice_in_a_model(resolve) -> None:  # type: ignore[no-untyped-def]
    model = resolve('view: a { label: "1" }\nview: a { label: "2" }\nexplore: a {}')
    assert codes(model) == [("LKML-E003", "m.model.lkml", 2)]
    assert show(model.views["a"]) == ["label=1"]


@pytest.mark.parametrize("second", ["dimension", "measure", "filter"])
def test_same_field_name_twice_in_a_view(resolve, second: str) -> None:  # type: ignore[no-untyped-def]
    model = resolve(f"view: a {{\n  dimension: x {{}}\n  {second}: x {{}}\n}}")
    assert codes(model) == [("LKML-E004", "m.model.lkml", 3)]


def test_child_measure_named_like_a_parent_dimension(resolve) -> None:  # type: ignore[no-untyped-def]
    model = resolve(
        "view: a { dimension: x {} }\nview: b { extends: [a] measure: x {} }"
        "\nview: c { extends: [b] }"
    )
    assert codes(model) == [("LKML-E004", "m.model.lkml", 2)]


def test_same_join_and_always_filter_in_parent_and_child(resolve) -> None:  # type: ignore[no-untyped-def]
    # Confirmed in Looker, see docs/designs/lookml-rules.md section 3
    model = resolve("""
explore: parent {
  view_name: one
  always_filter: { filters: [one.a: "1"] }
  join: two { type: cross relationship: many_to_one }
}
explore: child {
  extends: [parent]
  always_filter: { filters: [one.b: "2"] }
  join: two { view_label: "Changed" }
}
""")
    assert show(model.explores["child"]) == [
        "view_name=one",
        "always_filter(filters=[one.a:1] filters=[one.b:2])",
        "join:two(type=cross relationship=many_to_one view_label=Changed)",
    ]
    assert codes(model) == []


@pytest.mark.parametrize(
    ("kind", "parent", "child", "expected"),
    [
        (
            "explore",
            'conditionally_filter: { filters: [a: "1"] }',
            'conditionally_filter: { filters: [b: "2"] }',
            "conditionally_filter(filters=[b:2])",
        ),
        (
            "view",
            "derived_table: { explore_source: a { column: x {} } }",
            "derived_table: { explore_source: b { column: y {} } }",
            "derived_table(explore_source:b(column:y()))",
        ),
    ],
)
def test_undocumented_combinations_are_reported(  # type: ignore[no-untyped-def]
    resolve, kind: str, parent: str, child: str, expected: str
) -> None:
    model = resolve(f"{kind}: a {{ {parent} }}\n{kind}: b {{\n extends: [a]\n {child}\n}}")
    assert codes(model) == [("LKML-I003", "m.model.lkml", 4)]
    target = model.views if kind == "view" else model.explores
    assert show(target["b"]) == [expected]
