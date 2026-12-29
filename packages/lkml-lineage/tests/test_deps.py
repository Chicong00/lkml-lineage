"""Imported projects. "Remote" repositories are local git folders: no test uses the network."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from lkml_lineage import deps
from lkml_lineage.cli import main
from lkml_lineage.manifest import RemoteDependency
from lkml_lineage.model import ProjectError
from lkml_lineage.project import MissingDependenciesError, load_project

SHARED_URL = "https://git.example/shared.git"
CORE_URL = "git@git.example:core.git"
COMMIT = "a" * 40


@pytest.fixture(autouse=True)
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LKML_LINEAGE_CACHE_DIR", str(tmp_path / "cache"))
    # Send the made-up addresses to local folders
    monkeypatch.setattr(deps, "ALLOWED_PROTOCOLS", "file")
    rewrites = {SHARED_URL: tmp_path / "shared", CORE_URL: tmp_path / "core"}
    monkeypatch.setenv("GIT_CONFIG_COUNT", str(len(rewrites)))
    for i, (url, folder) in enumerate(rewrites.items()):
        monkeypatch.setenv(f"GIT_CONFIG_KEY_{i}", f"url.{folder.as_uri()}.insteadOf")
        monkeypatch.setenv(f"GIT_CONFIG_VALUE_{i}", url)


def write(folder: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return folder


def git(folder: Path, *args: str) -> str:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    result = subprocess.run(
        ["git", *identity, *args], cwd=folder, check=True, capture_output=True, text=True
    )
    return result.stdout.strip()


def commit(folder: Path, files: dict[str, str]) -> str:
    write(folder, files)
    if not (folder / ".git").exists():
        git(folder, "init", "--quiet")
    git(folder, "add", "--all")
    git(folder, "commit", "--quiet", "-m", "change")
    return git(folder, "rev-parse", "HEAD")


def remote(name: str, url: str, ref: str) -> str:
    return f'remote_dependency: {name} {{\n  url: "{url}"\n  ref: "{ref}"\n}}\n'


def importing_project(folder: Path, sha: str) -> Path:
    return write(
        folder,
        {
            "manifest.lkml": remote("shared", SHARED_URL, "main"),
            "manifest_lock.lkml": remote("shared", SHARED_URL, sha),
            "m.model.lkml": 'include: "//shared/views/*.view"',
        },
    )


def test_deps_downloads_the_locked_commit_not_the_newest(tmp_path: Path) -> None:
    locked = commit(tmp_path / "shared", {"views/a.view.lkml": "view: a {}"})
    commit(tmp_path / "shared", {"views/b.view.lkml": "view: b {}"})
    root = importing_project(tmp_path / "main", locked)

    with pytest.raises(MissingDependenciesError, match=r"shared.*lkml-lineage deps"):
        load_project(root)
    assert main(["deps", "--project", str(root)]) == 0

    project = load_project(root)
    assert project.models[0].files == ("//shared/views/a.view.lkml", "m.model.lkml")
    assert project.files["//shared/views/a.view.lkml"].file == "//shared/views/a.view.lkml"
    assert project.diagnostics == ()


def test_changed_lock_file_needs_a_new_download(tmp_path: Path) -> None:
    first = commit(tmp_path / "shared", {"views/a.view.lkml": "view: a {}"})
    root = importing_project(tmp_path / "main", first)
    assert main(["deps", "-p", str(root)]) == 0
    second = commit(tmp_path / "shared", {"views/b.view.lkml": "view: b {}"})
    importing_project(root, second)
    with pytest.raises(MissingDependenciesError):
        load_project(root)


def test_imported_project_can_import_another(tmp_path: Path) -> None:
    core = commit(tmp_path / "core", {"c.view.lkml": "view: c {}"})
    shared = commit(
        tmp_path / "shared",
        {
            "manifest.lkml": remote("core", CORE_URL, core),
            "views/a.view.lkml": 'include: "//core/c.view"\ninclude: "/base.view"\nview: a {}',
            "base.view.lkml": "view: base {}",
        },
    )
    root = importing_project(tmp_path / "main", shared)
    assert main(["deps", "-p", str(root)]) == 0
    assert load_project(root).models[0].files == (
        "//core/c.view.lkml",
        "//shared/base.view.lkml",
        "//shared/views/a.view.lkml",
        "m.model.lkml",
    )


def test_local_dependency_needs_a_folder(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(tmp_path / "other", {"a.view.lkml": "view: a {}"})
    root = write(
        tmp_path / "main",
        {
            "manifest.lkml": 'local_dependency: {\n  project: "other"\n}',
            "m.model.lkml": 'include: "//other/a.view"',
        },
    )
    assert main(["deps", "-p", str(root)]) == 3
    assert "--local other=" in capsys.readouterr().err
    assert main(["deps", "-p", str(root), "--local", f"other={tmp_path / 'other'}"]) == 0
    assert load_project(root).models[0].files == ("//other/a.view.lkml", "m.model.lkml")


def test_unused_dependency_is_not_needed(tmp_path: Path) -> None:
    manifest = remote("shared", SHARED_URL, "main")
    root = write(tmp_path / "main", {"manifest.lkml": manifest, "m.model.lkml": ""})
    assert load_project(root).diagnostics == ()


def test_broken_manifest_is_reported(tmp_path: Path) -> None:
    root = importing_project(tmp_path / "main", COMMIT)
    write(root, {"manifest.lkml": "remote_dependency: {"})
    found = [(d.code, d.file) for d in load_project(root).diagnostics]
    assert found == [("LKML-E002", "m.model.lkml"), ("LKML-E001", "manifest.lkml")]


@pytest.mark.parametrize(
    ("ref", "locked_url", "locked_ref", "expected"),
    [
        ("main", SHARED_URL, COMMIT, COMMIT),
        (COMMIT, None, None, COMMIT),
        (COMMIT, SHARED_URL, COMMIT, COMMIT),
        ("main", None, None, "is unknown"),
        (None, None, None, "is unknown"),
        ("main", CORE_URL, COMMIT, "disagree"),
        ("b" * 40, SHARED_URL, COMMIT, "disagree"),
        ("main", SHARED_URL, "main", "full commit SHA"),
    ],
)
def test_version_is_never_guessed(
    ref: str | None, locked_url: str | None, locked_ref: str | None, expected: str
) -> None:
    dependency = RemoteDependency("shared", SHARED_URL, ref, locked_url, locked_ref)
    if expected == COMMIT:
        assert dependency.commit() == COMMIT
    else:
        with pytest.raises(ProjectError, match=expected):
            dependency.commit()


@pytest.mark.parametrize(
    "url",
    [
        "ext::sh -c touch% /tmp/x",
        "--upload-pack=touch /tmp/x",
        "file:///tmp/shared",
        "/tmp/shared",
        "../shared",
        "git://git.example/shared.git",
        "http://git.example/shared.git",
        "ssh://-oProxyCommand=x/y",
        "-x@git.example:shared.git",
    ],
)
def test_unsafe_addresses_never_reach_git(url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_: object, **__: object) -> None:
        raise AssertionError("git was called")

    monkeypatch.setattr(subprocess, "run", fail)
    with pytest.raises(ProjectError, match="not supported"):
        deps.download(RemoteDependency("shared", url, COMMIT, None, None))


def test_failed_download_leaves_nothing_behind_and_hides_the_address(tmp_path: Path) -> None:
    commit(tmp_path / "shared", {"a.view.lkml": ""})
    dependency = RemoteDependency("shared", SHARED_URL, COMMIT, None, None)
    with pytest.raises(ProjectError, match="Cannot download") as error:
        deps.download(dependency)
    assert SHARED_URL not in str(error.value)
    assert deps.locate(dependency, tmp_path) is None
    assert [p for p in (tmp_path / "cache").rglob("*") if p.is_file()] == []


def test_deps_finds_the_project_from_a_subfolder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = write(tmp_path / "main", {"manifest.lkml": "", "models/m.model.lkml": ""})
    monkeypatch.chdir(root / "models")
    assert main(["deps"]) == 0
    assert str(root) in capsys.readouterr().err


def test_deps_errors_use_the_documented_exit_codes(tmp_path: Path) -> None:
    assert main(["deps", "-p", str(tmp_path / "missing")]) == 3
    with pytest.raises(SystemExit) as error:
        main(["deps", "-p", str(tmp_path), "--local", "no-equals-sign"])
    assert error.value.code == 2
