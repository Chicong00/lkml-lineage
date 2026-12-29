"""Weaknesses fixed by the security check: untrusted projects must not escape, hang or forge."""

import os
import random
import re
import subprocess
import time
from pathlib import Path

import pytest

from lkml_lineage import cli, deps, liquid, markdown, project, references
from lkml_lineage.git import Repository
from lkml_lineage.model import ProjectError, printable


def old_include(path: str) -> re.Pattern[str]:
    parts = path.split("/")
    name = lambda part: "[^/]*".join(map(re.escape, part.split("*")))  # noqa: E731
    regex = "".join("(?:[^/]+/)*" if p == "**" else name(p) + "/" for p in parts[:-1])
    return re.compile(regex + name(parts[-1]) + r"(?:\.lkml|\.lookml)?")


def test_include_patterns_match_as_before() -> None:
    random.seed(1)
    atoms = ["a", "b", ".", "view", "*", ".view", ".lkml"]
    word = lambda pool: "".join(random.choices(pool, k=random.randint(1, 4)))  # noqa: E731
    for _ in range(100_000):
        pattern = [word(atoms) for _ in range(random.randint(1, 3))]
        pattern = ["*" if "**" in p else p for p in pattern]
        pattern = [("**" if random.random() < 0.2 else p) for p in pattern[:-1]] + pattern[-1:]
        file = "/".join(word(atoms[:4] + atoms[5:]) for _ in range(random.randint(1, 4)))
        if {".", ".."} & set(pattern):
            continue  # normalised away before matching
        path = "/".join(pattern)
        expected = bool(old_include(path).fullmatch(file))
        assert project._compile(path, path)(file) == expected, (path, file)


def test_liquid_is_found_as_before() -> None:
    random.seed(2)
    atoms = ["{", "}", "%", "-", " ", "a", "{%", "%}", "{{", "}}", "\n"]
    for _ in range(100_000):
        text = "".join(random.choices(atoms, k=random.randint(0, 14)))
        expected = [m.span() for m in liquid._CODE.finditer(text)]
        assert [m.span() for m in liquid._code(text)] == expected, text


def test_sql_comments_are_found_as_before() -> None:
    random.seed(3)
    atoms = ["/", "*", "/*", "*/", "-", "--", "'", '"', "a", " ", "\n"]
    for _ in range(100_000):
        sql = "".join(random.choices(atoms, k=random.randint(0, 14)))
        expected = [m.span() for m in references._STRING_OR_COMMENT.finditer(sql)]
        assert [m.span() for m in references._strings_and_comments(sql)] == expected, sql


@pytest.mark.parametrize(
    "work",
    [
        lambda: project._compile("*a" * 30 + "*b", "x")("a" * 200 + ".lkml"),
        lambda: liquid.scan("{% " * 100_000),
        lambda: liquid.scan("{{ " * 100_000),
        lambda: liquid.scan("{{ " + "a" * 100_000 + " }}"),
        lambda: liquid.scan("{{ " + "a['" * 30_000 + " }}"),
        lambda: references.without_comments("/* " * 100_000),
    ],
)
def test_no_input_takes_forever(work) -> None:
    start = time.time()
    work()
    assert time.time() - start < 2


def test_control_characters_are_shown_as_escapes() -> None:
    assert printable("a\x1b[2J\nb\u202ec é") == "a\\x1b[2J\\nb\\u202ec é"


def commit(folder: Path) -> None:
    for args in (["init", "-qb", "main"], ["add", "."], ["commit", "-qm", "x"]):
        who = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
        subprocess.run(["git", *who, *args], cwd=folder, check=True)


def test_backslash_path_in_a_commit_is_refused(tmp_path: Path) -> None:
    if os.name == "nt":
        pytest.skip("Windows cannot create this file")
    root = tmp_path / "p"
    root.mkdir()
    (root / "..\\..\\evil.lkml").write_text("view: a {}\n")
    commit(root)
    repository = Repository(root)
    with pytest.raises(ProjectError, match="unsafe path"):
        repository.extract(repository.commit("HEAD"), tmp_path / "out")


def test_fsmonitor_of_the_repository_is_not_run(tmp_path: Path) -> None:
    (tmp_path / "a.view.lkml").write_text("view: a {}\n")
    commit(tmp_path)
    marker, hook = tmp_path / "ran", tmp_path / ".git" / "hook.sh"
    hook.write_text(f"#!/bin/sh\ntouch '{marker}'\n")
    hook.chmod(0o755)
    subprocess.run(["git", "config", "core.fsmonitor", str(hook)], cwd=tmp_path, check=True)
    repository = Repository(tmp_path)
    repository.files_on_disk()
    repository.uncommitted()
    assert not marker.exists()


def test_link_out_of_the_project_is_not_read(tmp_path: Path) -> None:
    root = tmp_path / "p"
    root.mkdir()
    (tmp_path / "outside").write_text("view: outside {}\n")
    (root / "inside.view.lkml").write_text("view: a {}\n")
    try:
        os.symlink(tmp_path / "outside", root / "out.view.lkml")
        os.symlink(root / "inside.view.lkml", root / "kept.view.lkml")
    except OSError:
        pytest.skip("links are not allowed here")
    loaded = project.load_project(root)
    assert [d.file for d in loaded.diagnostics if d.code == "LKML-E001"] == ["out.view.lkml"]
    assert not loaded.files["out.view.lkml"].items
    assert loaded.files["kept.view.lkml"].items


def test_git_is_not_taken_from_the_current_folder(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "git.exe").write_text("")
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ProjectError):
        deps._git_on_path(os.pathsep.join(["", "."]))
    assert deps._git_on_path(str(tmp_path)) == str(tmp_path / "git.exe")


@pytest.mark.parametrize("linked", ["manifest.lkml", "manifest_lock.lkml"])
@pytest.mark.parametrize("target", ["outside", "missing"])
def test_linked_manifest_is_not_read(tmp_path: Path, linked: str, target: str) -> None:
    root = tmp_path / "p"
    root.mkdir()
    (tmp_path / "outside").write_text('local_dependency: { project: "from_outside" }\n')
    (root / "manifest.lkml").write_text('project_name: "p"\n')
    (root / linked).unlink(missing_ok=True)
    try:
        os.symlink(tmp_path / target, root / linked)
    except OSError:
        pytest.skip("links are not allowed here")
    (root / "m.model.lkml").write_text('include: "//from_outside/*.view"\n')
    loaded = project.load_project(root)
    found = {(d.code, d.file) for d in loaded.diagnostics}
    assert ("LKML-E001", linked) in found
    assert ("LKML-E002", "m.model.lkml") in found  # the import is refused, not looked for


def test_file_name_cannot_add_a_line_to_messages(tmp_path: Path, capsys) -> None:
    if os.name == "nt":
        pytest.skip("Windows cannot create this file")
    (tmp_path / "manifest.lkml").write_text('project_name: "p"\n')
    (tmp_path / "a\nerror: forged.view.lkml").write_text("view: {\n")
    cli.main(["show", "view", "a", "--project", str(tmp_path), "--no-cache"])
    captured = capsys.readouterr()
    lines = (captured.out + captured.err).splitlines()
    assert not [line for line in lines if line.startswith("error: forged")]
    assert "a\\nerror: forged.view.lkml cannot be read" in captured.err


def test_unclear_name_is_still_listed_on_several_lines(tmp_path: Path, capsys) -> None:
    (tmp_path / "m.model.lkml").write_text('include: "*.view"\n')
    (tmp_path / "a.view.lkml").write_text("view: orders { dimension: amount {} }\n")
    assert cli.main(["show", "amoun", "--project", str(tmp_path), "--no-cache"]) == 2
    assert "Similar names:\n  " in capsys.readouterr().err


@pytest.mark.parametrize("mark", ["\u200e", "\u200f", "\u061c"])
def test_direction_marks_are_shown_as_escapes(mark: str) -> None:
    assert mark not in printable(f"a{mark}b")


@pytest.mark.parametrize("mark", ["\x1b", "\x07", "\u202e", "\u200f", "\u061c", "\n"])
def test_mermaid_labels_show_escapes(mark: str) -> None:
    label = markdown._escape(f"a{mark}b")
    assert f"#{ord(mark)};" not in label  # Mermaid would turn this back into the character
    assert label.startswith("a#92;")  # the backslash of the visible escape


def test_unknown_name_without_suggestions_is_escaped(tmp_path: Path, capsys) -> None:
    (tmp_path / "m.model.lkml").write_text('include: "*.view"\n')
    (tmp_path / "a.view.lkml").write_text("view: orders {}\n")
    name = "zzzzzzzz\x1b[2J\nerror: forged"
    assert cli.main(["show", name, "--project", str(tmp_path), "--no-cache"]) == 2
    err = capsys.readouterr().err
    assert "Similar names" not in err and "\x1b" not in err
    assert "\nerror: forged" not in err


@pytest.mark.parametrize("linked", ["manifest.lkml", "manifest_lock.lkml"])
def test_deps_says_that_a_linked_manifest_was_not_read(tmp_path: Path, linked: str, capsys) -> None:
    root = tmp_path / "p"
    root.mkdir()
    (tmp_path / "outside").write_text('project_name: "p"\n')
    (root / "manifest.lkml").write_text('project_name: "p"\n')
    (root / linked).unlink(missing_ok=True)
    try:
        os.symlink(tmp_path / "outside", root / linked)
    except OSError:
        pytest.skip("links are not allowed here")
    assert cli.main(["deps", "--project", str(root)]) == 0
    err = capsys.readouterr().err
    assert f"warning: {linked} was not read" in err
    assert "Nothing to download" not in err
