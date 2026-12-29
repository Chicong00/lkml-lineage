"""The text for a pull request (docs/designs/diff.md section 5)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from test_diff import commit, diff, edit, git, repo  # noqa: F401

from lkml_lineage.cli import main
from lkml_lineage.git import Repository
from lkml_lineage.markdown import MAX_BOXES, Links, to_markdown

HERE = Links("https://github.com/a/b/blob/{commit}/", "base123", "head123")


def boxes(text: str) -> dict[str, str]:
    return dict(re.findall(r'^\s*(n\d+)\["(.*)"\]$', text, re.M))


def arrows(text: str) -> set[tuple[str, str, str]]:
    names = boxes(text)
    found = re.findall(r"^  (n\d+) (-->|-\.->) (n\d+)$", text, re.M)
    return {(names[a], kind, names[b]) for a, kind, b in found}


def test_pull_request_text(diff) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    base = """
view: o {
  dimension: a { sql: ${TABLE}.a ;; }
  dimension: b { sql: ${TABLE}.b ;; }
  dimension: c { sql: ${a} ;; }
  dimension: d { sql: {% if o.a._in_query %} 1 {% endif %} ;; }
  dimension: e { sql: ${b} ;; }
}
view: p { extends: [o] dimension: e { sql: 1 ;; } }
explore: o {}"""
    head = base.replace("{TABLE}.a", "{TABLE}.z").replace(
        "  dimension: b { sql: ${TABLE}.b ;; }\n", ""
    )
    text = to_markdown(diff(base, head), ("main", "work"), HERE, [])
    assert "`main` (base123) → `work` (head123): 2 changed, 1 broken link, 4 affected" in text
    assert arrows(text) == {
        ("a<br/>modified: sql", "-->", "c"),
        ("a<br/>modified: sql", "-.->", "d"),
        ("a<br/>modified: sql", "-->", "a"),
        ("a", "-->", "c"),
        ("b<br/>deleted", "-->", "e<br/>broken"),
    }
    link = "https://github.com/a/b/blob"
    assert f"| `o.a` | modified: sql | [m.model.lkml:3]({link}/head123/m.model.lkml#L3) |" in text
    assert f"[m.model.lkml:4]({link}/base123/m.model.lkml#L4) |" in text  # deleted: the old code
    assert "| `o.e` | `o.b` |" in text
    assert "| `o.a` → `o.d` (conditional) |" in text
    assert "TABLE" not in text  # never SQL


def test_large_changes_are_collapsed_and_say_so(diff) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    def project(views: int, fields: int) -> str:
        names = [f"dimension: f{i} {{ sql: ${{x}} ;; }}" for i in range(fields)]
        root = f"view: v0 {{ dimension: x {{ sql: 1 ;; }} {' '.join(names)} }}"
        others = [f"view: v{i} {{ extends: [v0] }}" for i in range(1, views)]
        return "\n".join([root, *others])

    base = project(3, 20)
    text = to_markdown(diff(base, base.replace("sql: 1", "sql: 2")), ("a", "b"), HERE, [])
    assert "One box for each view." in text
    assert boxes(text)["n1"] == "v0<br/>20 affected, 1 modified"
    assert "<summary><b>Affected (62)</b></summary>" in text
    assert text.count("\n| `v0.x` → ") == 62  # the table is complete

    base = project(40, 1)
    text = to_markdown(diff(base, base.replace("sql: 1", "sql: 2")), ("a", "b"), HERE, [])
    assert f"{MAX_BOXES} of 40 shown" in text
    assert len(boxes(text)) == MAX_BOXES
    assert any(box.startswith("v0<br/>") for box in boxes(text).values())


def test_special_characters(diff) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    base = 'view: "o" { }\nview: v { dimension: a|b { sql: 1 ;; } dimension: c { sql: ${a|b} ;; } }'
    found = diff(base, base.replace("sql: 1", "sql: 2"))
    text = to_markdown(found, ("feature/a|b`c", "x"), HERE, ["a_b*.lkml"])
    assert "`feature/a\\|b'c`" in text
    for box in boxes(text).values():
        assert not set(box.replace("<br/>", "")) & set('|"<>')


def test_command(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:  # noqa: F811
    edit(repo, "sql: 1", "sql: 2")
    args = ["diff", "-p", str(repo), "--base", "main", "--format", "markdown"]
    assert main(args) == 0
    result = capsys.readouterr()
    assert "views/o.view.lkml has changes that are not committed" in result.err
    assert "0 changed" in result.out
    assert "mermaid" not in result.out
    commit(repo)
    out = repo.parent / "pr.md"
    assert main([*args, "--out", str(out)]) == 0
    assert "not committed" not in capsys.readouterr().err
    text = out.read_text(encoding="utf-8")
    assert "→ `work`" in text
    assert "| `o.a` | modified: sql | views/o.view.lkml:2 |" in text  # no remote, so no link


@pytest.mark.parametrize(
    ("remote", "address"),
    [
        ("https://github.com/a/b.git", "https://github.com/a/b"),
        ("https://user:secret@github.com/a/b", "https://github.com/a/b"),
        ("git@github.com:a/b.c.git", "https://github.com/a/b.c"),
        ("ssh://git@github.com:22/a/b.git", "https://github.com/a/b"),
        ("https://github.example.com/a/b", "https://github.example.com/a/b"),
        ("https://gitlab.com/a/b", None),
        ("git@github-work:a/b.git", None),
        ("../local", None),
    ],
)
def test_web_address(repo: Path, remote: str, address: str | None) -> None:  # noqa: F811
    git(repo, "remote", "add", "origin", remote)
    expected = f"{address}/blob/{{commit}}/views/" if address else None
    assert Repository(repo / "views").web_address() == expected
