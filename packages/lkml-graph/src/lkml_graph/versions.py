"""Load the two sides of a comparison (docs/designs/diff.md section 1)."""

from __future__ import annotations

import tempfile
from pathlib import Path

from lkml_graph.cache import ParseCache
from lkml_graph.git import Repository
from lkml_graph.model import ProjectError
from lkml_graph.parser import ParsedFile
from lkml_graph.project import MissingDependenciesError, Project, Version, load_project

Files = dict[str, ParsedFile]


def load_commit(
    repository: Repository, commit: str, cache: ParseCache | None, readable: Files | None = None
) -> Project:
    """``readable`` are the files of the other side, for those that cannot be parsed here."""
    with tempfile.TemporaryDirectory(prefix="lkml-graph-") as temporary:
        folder = Path(temporary).resolve()
        repository.extract(commit, folder)
        return load_project(folder, cache, Version(repository.root, None, readable or {}))


def load_base(
    repository: Repository, commit: str, cache: ParseCache | None, readable: Files | None = None
) -> Project:
    try:
        return load_commit(repository, commit, cache, readable)
    except MissingDependenciesError as error:
        names = ", ".join(d.name for d in error.dependencies)
        raise ProjectError(
            f"Commit {commit[:10]} imports projects or versions that are not on this computer: "
            f"{names}. Check out that commit, run 'lkml-graph deps', and go back"
        ) from error


def load_disk(repository: Repository, cache: ParseCache | None, readable: Files) -> Project:
    """The files on disk, without those that git ignores."""
    version = Version(None, repository.files_on_disk(), readable)
    return load_project(repository.root, cache, version)


def load_both(
    repository: Repository, base: str, head: str | None, cache: ParseCache | None
) -> tuple[Project, Project]:
    """Two commits, or a commit and the files on disk when ``head`` is None."""
    before = load_base(repository, base, cache)
    if head:
        after = load_commit(repository, head, cache, before.files)
    else:
        after = load_disk(repository, cache, before.files)
    if unreadable(before):
        before = load_base(repository, base, cache, after.files)
    return before, after


def unreadable(project: Project) -> set[str]:
    return {d.file for d in project.diagnostics if d.code == "LKML-E001"}
