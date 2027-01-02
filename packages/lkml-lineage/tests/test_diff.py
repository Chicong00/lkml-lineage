"""What changed, what depends on it and what is broken (docs/designs/diff.md)."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

from lkml_lineage.cli import main
from lkml_lineage.diff import Diff, compare
from lkml_lineage.graph import build_graph
from lkml_lineage.project import load_project

Run = Callable[..., Diff]


@pytest.fixture
def diff(tmp_path: Path) -> Run:
    def run(base: str, head: str, depth: int | None = None) -> Diff:
        graphs = []
        for name, text in (("base", base), ("head", head)):
            (tmp_path / name).mkdir(exist_ok=True)
            (tmp_path / name / "m.model.lkml").write_text(text, encoding="utf-8")
            graphs.append(build_graph(load_project(tmp_path / name)))
        return compare(graphs[0], graphs[1], depth)

    return run


def short(node_id: str) -> str:
    return node_id.removeprefix("model:m.").replace("view:", "").replace("dimension:", "")


def changes(found: Diff) -> dict[str, tuple[str, ...]]:
    return {short(c.node.id): (c.status, *c.parameters) for c in found.changes if c.part_of is None}


def impacts(found: Diff, exposure: bool = False) -> dict[str, str]:
    return {
        short(i.node.id): i.severity for i in found.impacts if exposure or i.severity != "related"
    }


def why(found: Diff, node: str) -> list[str]:
    (path,) = (i.why for i in found.impacts if short(i.node.id) == node)
    return [short(hop.node) for hop in path]


BASE = """
view: o {
  dimension: id { primary_key: yes sql: ${TABLE}.id ;; }
  dimension: amount { type: number sql: ${TABLE}.amount ;; }
  dimension: double { sql: ${amount} * 2 ;; html: <b>{{ id._value }}</b> ;; }
  dimension: maybe { sql: {% if o.amount._in_query %} 1 {% endif %} ;; }
  dimension: other {}
  dimension_group: made { type: time timeframes: [date, week] sql: ${TABLE}.made ;; }
  dimension: late { sql: ${made_week} ;; }
  measure: total { type: sum sql: ${double} ;; filters: [other: "a"] drill_fields: [amount] }
  measure: shows { type: count drill_fields: [amount] }
}
view: child {
  extends: [o]
  dimension: amount { sql: 0 ;; }
}
view: copy { extends: [o] }
view: c { dimension: id { primary_key: yes } }
explore: o { join: c { sql_on: ${o.id} = ${c.id} ;; relationship: many_to_one } }
"""


def test_nothing_changed(diff: Run) -> None:
    head = (
        BASE.replace("${TABLE}.amount ;;", '\n  ${TABLE}.amount -- same\n ;; label: "A"')
        .replace("<b>", "<i>")
        .replace("primary_key: yes sql: ${TABLE}.id ;;", "sql: ${TABLE}.id ;; primary_key: yes")
    )
    found = diff(BASE, head)
    assert (found.changes, found.broken, found.impacts, found.problems) == ((), (), (), ())


def test_changed_sql(diff: Run) -> None:
    found = diff(BASE, BASE.replace("${TABLE}.amount", "${TABLE}.net"))
    assert changes(found) == {"o.amount": ("modified", "sql")}
    assert found.changes[0].location and found.changes[0].location.start_line == 4
    assert impacts(found) == {
        "o.double": "affected",
        "o.measure:total": "affected",
        "o.maybe": "conditional",
        "copy.amount": "affected",
        "copy.double": "affected",
        "copy.measure:total": "affected",
        # Liquid in "copy" names view "o", which no explore of "copy" has
    }
    assert impacts(found, exposure=True)["o.measure:shows"] == "related"
    assert impacts(found, exposure=True)["explore:o"] == "related"
    assert why(found, "copy.amount") == ["o.amount", "copy.amount"]
    assert why(found, "o.measure:total") == ["o.amount", "o.double", "o.measure:total"]
    assert [(short(s.node.id), s.parameters) for s in found.stopped] == [("child.amount", ("sql",))]


def test_depth(diff: Run) -> None:
    found = diff(BASE, BASE.replace("${TABLE}.amount", "${TABLE}.net"), 1)
    assert impacts(found) == {
        "copy.amount": "affected",
        "o.double": "affected",
        "o.maybe": "conditional",
    }


def test_deleted_field(diff: Run) -> None:
    found = diff(BASE, BASE.replace("  dimension: other {}\n", ""))
    assert changes(found) == {"o.other": ("deleted",)}
    copies = {short(c.node.id): short(c.part_of or "") for c in found.changes if c.part_of}
    assert copies == {"copy.other": "o.other", "child.other": "o.other"}
    assert [
        (short(b.source.id), b.target, b.cause and short(b.cause.id)) for b in found.broken
    ] == [
        ("child.measure:total", "child.other", "child.other"),
        ("copy.measure:total", "copy.other", "copy.other"),
        ("o.measure:total", "o.other", "o.other"),
    ]
    assert impacts(found)["o.measure:total"] == "broken"
    assert found.problems


def test_removed_timeframe(diff: Run) -> None:
    found = diff(BASE, BASE.replace("[date, week]", "[date]"))
    assert changes(found) == {"o.made_week": ("deleted",)}
    assert impacts(found)["o.late"] == "broken"
    assert "o.made_date" not in impacts(found)


def test_added_field_and_its_copies(diff: Run) -> None:
    found = diff(
        BASE, BASE.replace("  dimension: other {}", "  dimension: other {}\n  dimension: new {}")
    )
    assert changes(found) == {"o.new": ("added",)}
    assert len(found.changes) == 3
    assert impacts(found) == {}


def test_measure_filter(diff: Run) -> None:
    found = diff(BASE, BASE.replace('[other: "a"]', '[other: "b"]'))
    assert changes(found) == {"o.measure:total": ("modified", "filters")}


def test_link_named_in_html(diff: Run) -> None:
    found = diff(BASE, BASE.replace("{{ id._value }}", "{{ other._value }}"))
    assert changes(found) == {"o.double": ("modified", "html")}
    assert impacts(found) == {}  # nothing is calculated from html


def test_table_of_a_view(diff: Run) -> None:
    found = diff(BASE, BASE.replace("view: c {", "view: c { sql_table_name: x ;;"))
    assert changes(found) == {"c": ("modified", "sql_table_name")}
    # The join condition uses c.id, and an explore only uses a join when it needs it
    assert impacts(found) == {
        "c.id": "affected",
        "explore:o.join:c": "affected",
        "explore:o": "conditional",
    }


def test_join(diff: Run) -> None:
    found = diff(BASE, BASE.replace("many_to_one", "one_to_one"))
    assert changes(found) == {"explore:o.join:c": ("modified", "relationship")}
    assert impacts(found) == {"explore:o": "conditional"}


@pytest.mark.parametrize(
    ("fields", "listed"),
    [("[ALL_FIELDS*, -v.secret]", False), ("[v.a]", False), ("[v.a, v.secret]", True)],
)
def test_a_change_does_not_reach_an_explore_that_leaves_the_field_out(
    diff: Run, fields: str, listed: bool
) -> None:
    base = f"""
view: v {{ dimension: a {{}} dimension: secret {{ sql: 1 ;; }} }}
explore: e {{ from: v view_name: v fields: {fields} }}
"""
    found = diff(base, base.replace("sql: 1", "sql: 2"))
    assert ("explore:e" in impacts(found, exposure=True)) is listed


def test_deleting_a_field_that_an_explore_leaves_out(diff: Run) -> None:
    base = """
view: v { dimension: a {} dimension: secret {} }
explore: v { fields: [ALL_FIELDS*, -v.secret] }
"""
    found = diff(base, base.replace("dimension: secret {}", ""))
    assert [(short(b.source.id), b.target) for b in found.broken] == [("explore:v", "v.secret")]


def test_deleted_view(diff: Run) -> None:
    head = BASE.replace("view: c { dimension: id { primary_key: yes } }\n", "")
    found = diff(BASE, head)
    assert changes(found) == {"c": ("deleted",)}
    assert [(short(b.source.id), b.target) for b in found.broken] == [
        ("explore:o.join:c", "c"),
        ("explore:o.join:c", "c.id"),
    ]


def test_deleted_parent(diff: Run) -> None:
    base = "view: a { dimension: x {} }\nview: b { extends: [a] dimension: y { sql: ${x} ;; } }"
    found = diff(base, base.replace("view: a { dimension: x {} }", ""))
    assert changes(found) == {"a": ("deleted",)}
    assert [(short(b.source.id), b.target) for b in found.broken] == [("b", "a"), ("b.y", "b.x")]


def test_changed_extends(diff: Run) -> None:
    base = """
view: a { dimension: x { sql: 1 ;; } dimension: gone {} }
view: b { dimension: x { sql: 2 ;; } dimension: new {} }
view: v { extends: [a] dimension: y { sql: ${x} ;; } }"""
    found = diff(base, base.replace("extends: [a]", "extends: [b]"))
    assert changes(found) == {"v": ("modified", "extends")}
    assert impacts(found) == {"v.x": "affected", "v.y": "affected"}
    assert why(found, "v.y") == ["v", "v.x", "v.y"]


def test_extended_sql(diff: Run) -> None:
    base = """
view: a { dimension: x { sql: 1 ;; } }
view: b { extends: [a] dimension: x { sql: ${EXTENDED} + 1 ;; } }
view: c { extends: [b] }"""
    found = diff(base, base.replace("sql: 1 ;;", "sql: 2 ;;"))
    assert changes(found) == {"a.x": ("modified", "sql")}
    assert impacts(found) == {"b.x": "affected", "c.x": "affected"}
    assert why(found, "c.x") == ["a.x", "b.x", "c.x"]
    found = diff(base, base.replace("+ 1", "+ 2"))
    assert changes(found) == {"b.x": ("modified", "sql")}


NATIVE = """
view: o { dimension: id {} dimension: day {} measure: n { type: sum sql: ${TABLE}.n ;; } }
explore: o {}
view: f {
  derived_table: { explore_source: o { column: id {} column: n {} filters: [o.day: "7 days"] } }
  dimension: id {}
  measure: most { type: max sql: ${TABLE}.n ;; }
}
"""


def test_native_derived_table(diff: Run) -> None:
    found = diff(NATIVE, NATIVE.replace("${TABLE}.n ;; } }", "${TABLE}.m ;; } }"))
    assert impacts(found) == {"f.measure:most": "affected"}  # not f.id
    found = diff(NATIVE, NATIVE.replace("7 days", "8 days"))
    assert changes(found) == {"f": ("modified", "explore_source")}
    assert impacts(found) == {"f.id": "affected", "f.measure:most": "affected"}
    found = diff(NATIVE, NATIVE.replace("column: n {}", "column: n {} column: x { field: o.n }"))
    assert impacts(found) == {}
    found = diff(NATIVE, NATIVE.replace("column: id {}", ""))
    assert changes(found) == {"f": ("modified", "column")}
    assert impacts(found) == {"f.id": "affected"}
    assert why(found, "f.id") == ["f", "f.id"]
    assert [d.code for d in found.problems] == ["LKML-I003"]
    found = diff(NATIVE, NATIVE.replace("explore: o {}", "explore: o { sql_always_where: 1=1 ;; }"))
    assert impacts(found) == {"f": "affected", "f.id": "affected", "f.measure:most": "affected"}


def test_an_old_broken_link_is_not_new(diff: Run) -> None:
    base = "view: a { dimension: x { sql: ${gone} ;; } dimension: y {} }"
    found = diff(base, "\n" + base.replace("dimension: y {}", "dimension: y { sql: 1 ;; }"))
    assert (found.broken, found.problems) == ((), ())


# --- the command ---


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    folder = tmp_path / "repo"
    (folder / "views").mkdir(parents=True)
    git(folder, "init", "-q", "-b", "main")
    (folder / "m.model.lkml").write_text('include: "/views/*"\nexplore: o {}\n')
    (folder / "views" / "o.view.lkml").write_text(
        "view: o {\n  dimension: a { sql: 1 ;; }\n  dimension: b { sql: ${a} ;; }\n}\n"
    )
    (folder / "views" / "ü x.view.lkml").write_text("view: x { dimension: z {} }\n", "utf-8")
    commit(folder)
    git(folder, "checkout", "-q", "-b", "work")
    return folder


def git(folder: Path, *args: str) -> str:
    who = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    result = subprocess.run(["git", *who, *args], cwd=folder, capture_output=True, check=True)
    return result.stdout.decode()


def commit(folder: Path) -> None:
    git(folder, "add", "-A")
    git(folder, "commit", "-q", "-m", "x")


def edit(folder: Path, old: str, new: str) -> None:
    path = folder / "views" / "o.view.lkml"
    path.write_text(path.read_text().replace(old, new))


def test_command_compares_the_files_on_disk(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    edit(repo, "sql: 1", "sql: 2")
    before = git(repo, "status", "--porcelain")
    assert main(["diff", "-p", str(repo), "--base", "main"]) == 0
    out = capsys.readouterr().out
    assert "1 changed, 0 broken links, 1 affected" in out
    assert "o.a  modified: sql  [views/o.view.lkml:2]" in out
    assert "o.a > o.b" in out
    assert git(repo, "status", "--porcelain") == before
    # Nothing is committed yet
    assert main(["diff", "-p", str(repo), "--base", "main", "--head", "work"]) == 0
    assert "0 changed" in capsys.readouterr().out


def test_newer_commits_on_main_are_not_changes(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    edit(repo, "sql: 1", "sql: 2")
    commit(repo)
    git(repo, "checkout", "-q", "main")
    (repo / "views" / "new.view.lkml").write_text("view: new {}\n")
    commit(repo)
    assert main(["diff", "-p", str(repo), "--base", "main", "--head", "work"]) == 0
    out = capsys.readouterr().out
    assert "1 changed" in out
    assert "new" not in out


def test_json_output(repo: Path, tmp_path: Path) -> None:
    edit(repo, "  dimension: a { sql: 1 ;; }\n", "")
    commit(repo)
    out = tmp_path / "d.json"
    args = ["diff", "-p", str(repo), "--base", "main", "--head", "HEAD", "--format", "json"]
    assert main([*args, "--out", str(out)]) == 0
    first = out.read_bytes()
    found = json.loads(first)
    assert found["complete"] is True
    assert found["changes"][0]["status"] == "deleted"
    assert found["broken"][0]["cause"] == "model:m.view:o.dimension:a"
    assert main([*args, "--no-cache", "--out", str(out)]) == 0
    assert out.read_bytes() == first


def test_unreadable_file_does_not_look_deleted(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    edit(repo, "dimension: b {", "dimension: b ")
    assert main(["diff", "-p", str(repo), "--base", "main"]) == 0
    out = capsys.readouterr().out
    assert "INCOMPLETE: views/o.view.lkml" in out
    assert "0 changed, 0 broken links, 0 affected" in out
    commit(repo)  # and the other way round
    git(repo, "branch", "-f", "main")
    edit(repo, "dimension: b ", "dimension: b {")
    assert main(["diff", "-p", str(repo), "--base", "main"]) == 0
    assert "0 changed, 0 broken links, 0 affected" in capsys.readouterr().out


def test_ignored_files_do_not_count(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (repo / ".gitignore").write_text("views/mine.view.lkml\n")
    (repo / "views" / "mine.view.lkml").write_text("view: mine {}\n")
    (repo / "views" / "new.view.lkml").write_text("view: new {}\n")
    main(["diff", "-p", str(repo), "--base", "main"])
    out = capsys.readouterr().out
    assert "view new  added" in out
    assert "mine" not in out


@pytest.mark.parametrize(
    ("change", "level", "code"),
    [
        (("sql: 1", "sql: 2"), "none", 0),
        (("sql: 1", "sql: 2"), "broken", 0),
        (("sql: 1", "sql: 2"), "impacted", 1),
        (("dimension: a ", "dimension: c "), "broken", 1),
        (("dimension: b { sql: ${a}", "dimension: b { sql: 3"), "impacted", 0),
        (("dimension: b { sql: ${a}", "dimension: b { sql: 3"), "changed", 1),
    ],
)
def test_fail_on(repo: Path, change: tuple[str, str], level: str, code: int) -> None:
    edit(repo, *change)
    assert main(["diff", "-p", str(repo), "--base", "main", "--fail-on", level]) == code


def test_project_errors(repo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    for ref in ("nope", "--output=x"):
        assert main(["diff", "-p", str(repo), f"--base={ref}"]) == 3
        assert "is not a branch, tag or commit" in capsys.readouterr().err
    git(repo, "checkout", "-q", "--orphan", "alone")
    edit(repo, "sql: 1", "sql: 2")
    commit(repo)
    assert main(["diff", "-p", str(repo), "--base", "main"]) == 3
    assert "no common commit" in capsys.readouterr().err
    (tmp_path / "plain").mkdir()
    assert main(["diff", "-p", str(tmp_path / "plain"), "--base", "main"]) == 3


def test_project_in_a_subfolder(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    git(repo, "checkout", "-q", "main")
    (repo / "sub").mkdir()
    git(repo, "mv", "views", "m.model.lkml", "sub")
    commit(repo)
    path = repo / "sub" / "views" / "o.view.lkml"
    path.write_text(path.read_text().replace("sql: 1", "sql: 2"))
    assert main(["diff", "-p", str(repo / "sub"), "--base", "main"]) == 0
    assert "o.a  modified: sql  [views/o.view.lkml:2]" in capsys.readouterr().out


def test_a_view_in_two_models_is_listed_once(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / "n.model.lkml").write_text('include: "/views/*"\n')
    commit(repo)
    git(repo, "branch", "-f", "main")
    edit(repo, "sql: 1", "sql: 2")
    assert main(["diff", "-p", str(repo), "--base", "main"]) == 0
    assert "1 changed, 0 broken links, 1 affected" in capsys.readouterr().out


def test_every_random_change_is_found(diff: Run) -> None:
    """The same change made in a chain of views always reaches the end."""
    for size in (1, 5, 40):
        views = ["view: v0 { dimension: x { sql: 1 ;; } }"] + [
            f"view: v{i} {{ dimension: x {{ sql: ${{v{i - 1}.x}} ;; }} }}" for i in range(1, size)
        ]
        joins = " ".join(f"join: v{i} {{ sql_on: 1=1 ;; }}" for i in range(1, size))
        base = "\n".join([*views, f"explore: v0 {{ {joins} }}"])
        found = diff(base, base.replace("sql: 1 ;;", "sql: 2 ;;"))
        assert len(impacts(found)) == size - 1
        if size > 1:
            assert len(why(found, f"v{size - 1}.x")) == size


AGGREGATE = """
view: o {
  dimension: id {}
  dimension: channel {}
  measure: total { type: sum sql: ${TABLE}.x ;; }
}
view: c { dimension: id { sql: 1 ;; } }
explore: o {
  join: c { sql_on: ${o.id} = ${c.id} ;; }
  aggregate_table: t { query: { dimensions: [o.channel] measures: [o.total] } }
}
"""


def test_deleted_field_of_an_aggregate_table_is_a_broken_link(diff: Run) -> None:
    found = diff(AGGREGATE, AGGREGATE.replace("  dimension: channel {}\n", ""))
    [broken] = found.broken
    assert (short(broken.source.id), broken.severity) == ("explore:o", "related")
    assert broken.cause and broken.cause.name == "channel"


def test_aggregate_table_does_not_make_its_explore_affected(diff: Run) -> None:
    found = diff(AGGREGATE, AGGREGATE.replace("${TABLE}.x", "${TABLE}.y"))
    assert impacts(found, exposure=True) == {"o": "related", "explore:o": "related"}


def test_always_joined_view_always_affects_the_explore(diff: Run) -> None:
    def run(base: str) -> dict[str, str]:
        return impacts(diff(base, base.replace("sql: 1 ;;", "sql: 2 ;;")))

    assert run(AGGREGATE)["explore:o"] == "conditional"
    always = AGGREGATE.replace("  aggregate_table", "  always_join: [c]\n  aggregate_table")
    assert run(always)["explore:o"] == "affected"
