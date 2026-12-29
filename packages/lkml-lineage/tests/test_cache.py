"""The scan cache: it may only make a scan faster, never change its result."""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

import pytest

from lkml_lineage import cache as cache_module
from lkml_lineage import parser
from lkml_lineage.cache import ParseCache
from lkml_lineage.cli import main
from lkml_lineage.parser import parse_file

FIXTURES = Path(__file__).parent / "fixtures"
VIEW = 'view: a { dimension: x { sql: 1 ;; } measure: m { filters: [x: "1"] drill_fields: [x] } }'


@pytest.fixture
def project(tmp_path: Path) -> Path:
    (tmp_path / "m.model.lkml").write_text('include: "/*.view"', encoding="utf-8")
    (tmp_path / "a.view.lkml").write_text(VIEW, encoding="utf-8")
    (tmp_path / "b.view.lkml").write_text("view: b {}", encoding="utf-8")
    return tmp_path


@pytest.fixture
def parsed(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The files that are really parsed."""
    files: list[str] = []
    original = parser.parse_bytes

    def spy(data: bytes, file: str) -> parser.ParsedFile:
        files.append(file)
        return original(data, file)

    monkeypatch.setattr(parser, "parse_bytes", spy)
    return files


def scan(project: Path, capsys: pytest.CaptureFixture[str], *flags: str) -> str:
    assert main(["scan", "-p", str(project), "--out", "-", *flags]) == 0
    return capsys.readouterr().out


def test_only_changed_files_are_parsed(
    project: Path, parsed: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    first = scan(project, capsys)
    assert len(parsed) == 3
    parsed.clear()
    assert scan(project, capsys) == first
    assert parsed == []

    # Same size and same time, so only the content tells that it changed
    file = project / "b.view.lkml"
    times = file.stat()
    file.write_text("view: c {}", encoding="utf-8")
    os.utime(file, ns=(times.st_atime_ns, times.st_mtime_ns))
    changed = scan(project, capsys)
    assert parsed == ["b.view.lkml"]
    assert "view:c" in changed
    assert "view:b" not in changed
    assert changed == scan(project, capsys, "--no-cache")


def test_moved_file_has_its_new_name(
    project: Path, parsed: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    scan(project, capsys)
    parsed.clear()
    (project / "b.view.lkml").rename(project / "moved.view.lkml")
    assert "moved.view.lkml" in scan(project, capsys)
    assert parsed == []


def test_every_fixture_survives_the_cache(tmp_path: Path) -> None:
    files = sorted(p for p in FIXTURES.rglob("*.lkml"))
    assert files
    cache = ParseCache(tmp_path)
    for file in files:
        assert cache.parse_file(file, FIXTURES) == parse_file(file, FIXTURES)
    assert cache.save() is None
    again = ParseCache(tmp_path)
    assert again.saved
    for file in files:
        assert again.parse_file(file, FIXTURES) == parse_file(file, FIXTURES)


def test_errors_are_reported_every_time(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (project / "b.view.lkml").write_text("view: b {", encoding="utf-8")
    first = scan(project, capsys)
    assert "LKML-E001" in first
    assert scan(project, capsys) == first


@pytest.mark.parametrize("damage", [b"", b"not a cache", b"0" * 64 + b"\n{}"])
def test_damaged_cache_is_written_again(
    project: Path, parsed: list[str], capsys: pytest.CaptureFixture[str], damage: bytes
) -> None:
    first = scan(project, capsys)
    path = ParseCache(project).path
    good = path.read_bytes()
    for content in (damage, good[:-5], good.replace(b"dimension", b"parameter")):
        path.write_bytes(content)
        parsed.clear()
        assert scan(project, capsys) == first
        assert len(parsed) == 3
        assert path.read_bytes() == good


def test_cache_of_another_version_is_ignored(
    project: Path,
    parsed: list[str],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scan(project, capsys)
    parsed.clear()
    monkeypatch.setattr(cache_module, "_version", lambda: "newer")
    scan(project, capsys)
    assert len(parsed) == 3


def test_no_cache_stores_nothing(
    project: Path, own_cache: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    scan(project, capsys, "--no-cache")
    assert list(own_cache.rglob("*")) == []


def test_removed_files_leave_the_cache(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    scan(project, capsys)
    (project / "a.view.lkml").unlink()
    scan(project, capsys)
    assert len(ParseCache(project).saved) == 2


def test_scan_works_when_the_cache_cannot_be_written(
    project: Path, own_cache: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (own_cache / "parsed").write_text("a file where the folder should be", encoding="utf-8")
    assert main(["scan", "-p", str(project)]) == 0
    output = capsys.readouterr()
    assert "the cache was not saved" in output.err
    assert "Nodes:" in output.out


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no such permission bits")
def test_only_the_user_can_read_the_cache(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    scan(project, capsys)
    path = ParseCache(project).path
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert [p.name for p in path.parent.iterdir()] == [path.name]  # no temporary files left
