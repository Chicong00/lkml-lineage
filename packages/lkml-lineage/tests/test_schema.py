"""The published JSON Schema must describe exactly what the tool writes."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from importlib.resources import files
from pathlib import Path
from typing import Any

import pytest

from lkml_lineage.graph import SCHEMA_VERSION, build_graph, to_json
from lkml_lineage.project import load_project

SCHEMA: dict[str, Any] = json.loads(
    files("lkml_lineage").joinpath("graph.schema.json").read_text(encoding="utf-8")
)
SAMPLE = Path(__file__).parent / "fixtures" / "sample_project"

# Uses every kind of node and edge, and every attribute
EVERYTHING = """
include: "d.dashboard"
datagroup: d { label: "D" max_cache_age: "1 hour" interval_trigger: "1 hour" }
persist_with: d
view: base {
  extension: required
  dimension: id { primary_key: yes hidden: no type: number sql: ${TABLE}.id ;; }
  dimension: kept {}
  set: s { fields: [id] }
}
view: a {
  extends: [base]
  dimension: id { sql: ${TABLE}.other ;; }
  dimension_group: made { type: time timeframes: [date] sql: ${TABLE}.m ;; }
  dimension_group: since { type: duration intervals: [day] }
  measure: n { type: count drill_fields: [s*, -kept] }
  filter: f { type: string }
  parameter: p { type: string }
  dimension: x { sql: {% if p._parameter_value == 'a' %} 1 {% endif %} -- ${id}
    ;; }
  dimension: twice { sql: ${id} ;;
    required_fields: [id] }
  dimension: y { sql: ${b.c} + ${gone} ;; }
}
view: +a { label: "Refined" }
view: b { sql_table_name: {% parameter q %} ;; parameter: q {} dimension: c {} }
view: native { derived_table: { explore_source: e { column: c { field: b.c } } } }
view: stored { derived_table: { persist_for: "1 hour"
  sql: SELECT {% if native._in_query %} ${b.SQL_TABLE_NAME} {% endif %} ;; } }
explore: e { from: a join: b { type: inner relationship: one_to_one sql_on: ${e.id} = ${b.c} ;; } }
explore: a { fields: [ALL_FIELDS*, -a.y] }
explore: only_a { view_name: a }
"""
DASHBOARD = """
- dashboard: d
  filters:
  - {name: f, field: a.id, explore: a}
  elements:
  - {name: t, type: table, explore: a, fields: [a.id]}
"""


@pytest.fixture
def document(tmp_path: Path) -> dict[str, Any]:
    (tmp_path / "m.model.lkml").write_text(EVERYTHING, encoding="utf-8")
    (tmp_path / "d.dashboard.lookml").write_text(DASHBOARD, encoding="utf-8")
    result: dict[str, Any] = json.loads(to_json(build_graph(load_project(tmp_path))))
    return result


def known(definition: str, field: str) -> set[str]:
    choices = SCHEMA["$defs"][definition]["properties"][field]["anyOf"]
    return {choice["const"] for choice in choices if "const" in choice}


def test_version() -> None:
    assert SCHEMA["properties"]["schema_version"]["const"] == SCHEMA_VERSION


def test_schema_lists_exactly_what_is_written(document: dict[str, Any]) -> None:
    nodes, edges = document["nodes"], document["edges"]
    assert {n["kind"] for n in nodes} == known("node", "kind")
    assert {n["origin"] for n in nodes} == known("node", "origin")
    assert {e["kind"] for e in edges} == known("edge", "kind")
    for items, definition in ((nodes, "node"), (edges, "edge")):
        described = SCHEMA["$defs"][definition]["properties"]
        assert {key for item in items for key in item} == set(described)
        attrs = SCHEMA["$defs"][f"{definition}_attrs"]["properties"]
        assert {key for item in items for key in item["attrs"]} == set(attrs)
    described = SCHEMA["$defs"]["diagnostic"]["properties"]
    assert {key for item in document["diagnostics"] for key in item} == set(described)


def test_every_part_of_the_schema_is_explained() -> None:
    for name, definition in SCHEMA["$defs"].items():
        for key, value in definition.get("properties", {}).items():
            if name.endswith("attrs") and value.get("type") != "boolean":
                assert "description" in value, (name, key)


@pytest.fixture
def validate() -> Callable[[dict[str, Any]], None]:
    jsonschema = pytest.importorskip("jsonschema")
    jsonschema.Draft202012Validator.check_schema(SCHEMA)
    validator = jsonschema.Draft202012Validator(SCHEMA)

    def run(document: dict[str, Any]) -> None:
        error = next(iter(validator.iter_errors(document)), None)
        if error:
            raise ValueError(f"{error.json_path}: {error.message}")

    return run


def test_output_is_valid(
    document: dict[str, Any], validate: Callable[[dict[str, Any]], None]
) -> None:
    validate(document)
    validate(json.loads(to_json(build_graph(load_project(SAMPLE)))))


def test_newer_output_is_still_valid(
    document: dict[str, Any], validate: Callable[[dict[str, Any]], None]
) -> None:
    document["new"] = 1
    document["nodes"][0] |= {"kind": "column", "new": 1}
    document["nodes"][0]["attrs"]["new"] = 1
    validate(document)


@pytest.mark.parametrize(
    ("place", "key", "value"),
    [
        ("nodes", "kind", 1),
        ("nodes", "source_location", {"file": "a", "start_line": 0, "end_line": 1}),
        ("nodes", "attrs", {"hidden": "yes"}),
        ("nodes", "attrs", {"sql_hash": "SELECT 1"}),
        ("edges", "resolved", None),
        ("edges", "attrs", {"via": []}),
        ("diagnostics", "code", "E001"),
    ],
)
def test_wrong_output_is_not_valid(
    document: dict[str, Any],
    validate: Callable[[dict[str, Any]], None],
    place: str,
    key: str,
    value: object,
) -> None:
    changed = copy.deepcopy(document)
    changed[place][0][key] = value
    with pytest.raises(ValueError, match=place):
        validate(changed)
    del changed[place][0][key]
    with pytest.raises(ValueError, match=place):
        validate(changed)
