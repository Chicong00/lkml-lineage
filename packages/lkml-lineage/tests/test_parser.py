from __future__ import annotations

from pathlib import Path

import pytest

from lkml_lineage.model import Severity
from lkml_lineage.parser import Block, ListParam, Param, ParsedFile, parse_file, parse_text

FIXTURES = Path(__file__).parent / "fixtures" / "parser"


@pytest.fixture(scope="module")
def tricky() -> ParsedFile:
    parsed = parse_file(FIXTURES / "tricky.view.lkml", FIXTURES)
    assert parsed.diagnostics == ()
    return parsed


def find(parent: ParsedFile | Block, key: str, name: str | None = None) -> Block:
    items = parent.items
    return next(i for i in items if isinstance(i, Block) and (i.key, i.name) == (key, name))


def lines(item: Block | Param | ListParam) -> tuple[int, int]:
    return item.start_line, item.end_line


def only_error(parsed: ParsedFile) -> tuple[int, str]:
    """A failed file has no items and exactly one LKML-E001."""
    assert parsed.items == ()
    (diagnostic,) = parsed.diagnostics
    assert diagnostic.code == "LKML-E001"
    assert diagnostic.severity is Severity.ERROR
    assert diagnostic.file == parsed.file
    return diagnostic.line, diagnostic.message


def test_top_level_items_keep_file_order(tricky: ParsedFile) -> None:
    names = [(i.key, i.name if isinstance(i, Block) else None) for i in tricky.items]
    assert names == [
        ("include", None),
        ("view", "orders"),
        ("view", "big_orders"),
        ("view", "+orders"),
    ]


@pytest.mark.parametrize(
    ("key", "name", "expected"),
    [
        ("derived_table", None, (6, 11)),
        ("dimension", "id", (13, 13)),
        ("dimension", "status", (15, 24)),
        ("dimension_group", "created", (26, 34)),
        ("measure", "open_count", (36, 39)),
    ],
)
def test_nested_block_lines(
    tricky: ParsedFile, key: str, name: str | None, expected: tuple[int, int]
) -> None:
    assert lines(find(find(tricky, "view", "orders"), key, name)) == expected


def test_view_lines_exclude_comments_between_views(tricky: ParsedFile) -> None:
    assert lines(find(tricky, "view", "orders")) == (4, 40)
    assert lines(find(tricky, "view", "big_orders")) == (43, 45)
    assert lines(find(tricky, "view", "+orders")) == (47, 47)


def test_multi_line_params_span_to_their_terminator(tricky: ParsedFile) -> None:
    view = find(tricky, "view", "orders")
    table_sql = find(view, "derived_table").param("sql")
    label = find(view, "dimension", "status").param("label")
    group = find(view, "dimension_group", "created")
    created_sql, timeframes = group.param("sql"), group.list_param("timeframes")
    assert table_sql and label and created_sql and timeframes
    assert lines(table_sql) == (8, 10)
    assert table_sql.value.endswith("WHERE kind = 'CAKE'")
    assert lines(label) == (16, 17)
    assert lines(created_sql) == (32, 33)
    assert created_sql.value == "${TABLE}.created_at"
    assert lines(timeframes) == (28, 31)
    assert timeframes.values == ("raw", "date")


def test_repeated_blocks_are_all_kept(tricky: ParsedFile) -> None:
    status = find(find(tricky, "view", "orders"), "dimension", "status")
    assert [lines(link) for link in status.blocks("link")] == [(22, 22), (23, 23)]


def test_filter_lists_keep_their_pairs(tricky: ParsedFile) -> None:
    filters = find(find(tricky, "view", "orders"), "measure", "open_count").list_param("filters")
    assert filters is not None
    assert [(p.key, p.value) for p in filters.pairs] == [("status", "Open"), ("id", ">0")]
    assert filters.values == ()


def test_file_path_is_relative_with_forward_slashes(tmp_path: Path) -> None:
    path = tmp_path / "views" / "a.view.lkml"
    path.parent.mkdir()
    path.write_text("view: a {}", encoding="utf-8")
    assert parse_file(path, tmp_path).file == "views/a.view.lkml"


def test_windows_file_parses_the_same(tmp_path: Path, tricky: ParsedFile) -> None:
    text = (FIXTURES / "tricky.view.lkml").read_text(encoding="utf-8")
    path = tmp_path / "tricky.view.lkml"
    path.write_bytes(b"\xef\xbb\xbf" + text.replace("\n", "\r\n").encode())
    assert parse_file(path, tmp_path) == tricky


@pytest.mark.parametrize("text", ["", "\n\n", "# only a comment\n"])
def test_empty_files_are_valid(text: str) -> None:
    assert parse_text(text, "a.lkml") == ParsedFile("a.lkml")


def test_escaped_newline_in_a_string_still_counts_as_a_line() -> None:
    parsed = parse_text('view: a {\n  label: "x\\\ny"\n}\n', "a.lkml")
    assert lines(find(parsed, "view", "a")) == (1, 4)


def test_syntax_error_fixture_reports_the_line() -> None:
    line, _ = only_error(parse_file(FIXTURES / "syntax_error.view.lkml", FIXTURES))
    assert line == 3


@pytest.mark.parametrize(
    ("text", "line", "message"),
    [
        # lkml loops forever on this one
        ('view: a {\n  label: "x" ;\n}', 2, "';'"),
        # lkml raises IndexError on these two
        ("view: a {\n  sql: x\n}", 2, "';;'"),
        ('view: a {\n  label: "x\n}', 2, "quote"),
        # lkml ignores everything after the extra brace
        ("view: a {}\n}\nview: b {}", 2, "'}'"),
        ("view: a {\n  dimension: b {\n  }\n", 1, "never closed"),
        ("view: a {\n  fields: [x }\n", 2, "'}'"),
        # lkml raises KeyError
        ('view: a {\n  label: "x"\n  label: "y"\n}', 3, "label"),
        # lkml ignores everything after a NUL
        ("view: a {}\n\0view: b {}", 2, "NUL"),
    ],
)
def test_malformed_text_becomes_one_diagnostic(text: str, line: int, message: str) -> None:
    actual_line, actual_message = only_error(parse_text(text, "a.lkml"))
    assert actual_line == line
    assert message in actual_message


def test_unreadable_files_become_diagnostics(tmp_path: Path) -> None:
    bad = tmp_path / "latin1.view.lkml"
    bad.write_bytes(b'view: a {\n  label: "caf\xe9"\n}')
    line, message = only_error(parse_file(bad, tmp_path))
    assert line == 2
    assert "UTF-8" in message

    only_error(parse_file(tmp_path / "missing.view.lkml", tmp_path))


def test_very_deep_nesting_does_not_crash() -> None:
    only_error(parse_text("a: {" * 5000 + "}" * 5000, "a.lkml"))


def test_no_truncation_or_deletion_ever_raises() -> None:
    text = (FIXTURES / "tricky.view.lkml").read_text(encoding="utf-8")
    for i in range(len(text)):
        for broken in (text[:i], text[:i] + text[i + 1 :]):
            parsed = parse_text(broken, "a.lkml")
            assert not (parsed.items and parsed.diagnostics)
