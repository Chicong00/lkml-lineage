"""lkml-lineage show: what one object uses and what uses it."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lkml_lineage.cli import main

VIEWS = """
view: a {
  sql_table_name: t ;;
  dimension: id {}
  dimension: price { type: number sql: ${id} ;; html: {{ c.x._value }} ;; }
  measure: total { type: sum sql: ${price} ;; drill_fields: [id] }
  measure: bad { type: sum sql: ${gone} ;; }
}
view: c { sql_table_name: ct ;; dimension: x { sql: SECRET_SQL ;; } }
"""
MODEL = 'include: "v.view"\nexplore: a { join: c { sql_on: ${a.id} = ${c.x} ;; } }\n'


@pytest.fixture
def shop(tmp_path: Path) -> Path:
    (tmp_path / "v.view.lkml").write_text(VIEWS, encoding="utf-8")
    (tmp_path / "m.model.lkml").write_text(MODEL, encoding="utf-8")
    return tmp_path


def show(shop: Path, *args: str) -> int:
    return main(["show", *args, "--project", str(shop), "--no-cache"])


def test_text(shop: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert show(shop, "a.price") == 0
    assert capsys.readouterr().out == (
        "dimension a.price (number)  [v.view.lkml:5]\n"
        "\n"
        "Uses:\n"
        "  a.id  [v.view.lkml:4]\n"
        "  c.x  conditional, cannot change a value  [v.view.lkml:9]\n"
        "\n"
        "Used by:\n"
        "  a.total  [v.view.lkml:6]\n"
        "\n"
        "Explores: a\n"
    )


def test_steps_are_indented_and_depth_ends_them(
    shop: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    show(shop, "a.total")
    assert (
        "  a.price  [v.view.lkml:5]\n    a.id  [v.view.lkml:4]\n    c.x  "
        in capsys.readouterr().out
    )
    show(shop, "a.total", "--depth", "1")
    out = capsys.readouterr().out
    assert "a.price" in out
    assert "c.x" not in out
    assert "Used by: nothing" in out


def test_not_found_is_said(shop: Path, capsys: pytest.CaptureFixture[str]) -> None:
    show(shop, "a.bad")
    assert "  a.gone  not found\n" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("name", "found"),
    [
        (["explore", "a"], "model:m.explore:a"),
        (["explore a"], "model:m.explore:a"),
        (["c"], "model:m.view:c"),
        (["dimension", "a.id"], "model:m.view:a.dimension:id"),
        (["model:m.view:a.dimension:id"], "model:m.view:a.dimension:id"),
        (["join", "a.c"], "model:m.explore:a.join:c"),
        (["table", "t"], "table:t"),
        (["model", "m"], "model:m"),
    ],
)
def test_names(shop: Path, capsys: pytest.CaptureFixture[str], name: list[str], found: str) -> None:
    assert show(shop, *name, "--format", "json") == 0
    assert json.loads(capsys.readouterr().out)["object"]["id"] == found


def test_unclear_names_are_listed_and_not_chosen(
    shop: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert show(shop, "a") == 2
    err = capsys.readouterr().err
    assert "explore a (model m)" in err and "view a (model m)" in err
    (shop / "n.model.lkml").write_text(MODEL, encoding="utf-8")
    assert show(shop, "a.id") == 2
    assert "a.id (model m)" in capsys.readouterr().err
    assert show(shop, "a.id", "--model", "n") == 0
    assert "(model" not in capsys.readouterr().out
    assert show(shop, "a.pric", "--model", "n") == 2
    assert "Similar names:\n  a.price\n" in capsys.readouterr().err
    assert show(shop, "a.id", "--model", "zz") == 2


def test_json(shop: Path, capsys: pytest.CaptureFixture[str]) -> None:
    show(shop, "a.total", "--format", "json")
    text = capsys.readouterr().out
    found = json.loads(text)
    assert [(x["name"], x["through"]) for x in found["uses"]] == [
        ("a.id", "model:m.view:a.dimension:price"),
        ("a.price", "model:m.view:a.measure:total"),
        ("c.x", "model:m.view:a.dimension:price"),
    ]
    assert found["explores"] == ["model:m.explore:a"]
    assert "SECRET_SQL" not in text
    shown = {found["object"]["id"], *(x["id"] for x in found["uses"] + found["used_by"])}
    assert all(link["source"] in shown for link in found["links"])


def test_a_long_list_says_what_is_missing(shop: Path, capsys: pytest.CaptureFixture[str]) -> None:
    fields = "\n".join(f"  dimension: d{i} {{ sql: ${{id}} ;; }}" for i in range(250))
    (shop / "v.view.lkml").write_text(
        VIEWS.replace("dimension: id {}", f"dimension: id {{}}\n{fields}")
    )
    show(shop, "a.id")
    assert "The nearest 200 of 253 objects. --format json has all." in capsys.readouterr().out
    show(shop, "a.id", "--format", "json")
    assert len(json.loads(capsys.readouterr().out)["used_by"]) == 253


def test_a_table_has_no_model(shop: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (shop / "v.view.lkml").write_text(VIEWS.replace("ct ;;", "c ;;"))
    assert show(shop, "c") == 2
    assert capsys.readouterr().err.endswith("  view c (model m)\n  table c\n")


def test_circle(shop: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (shop / "v.view.lkml").write_text(
        "view: a { dimension: id { sql: ${b} ;; } dimension: b { sql: ${id} ;; } }\n"
        "view: c { dimension: x {} }"
    )
    assert show(shop, "a.id") == 0
    assert capsys.readouterr().out.count("a.b") == 2
