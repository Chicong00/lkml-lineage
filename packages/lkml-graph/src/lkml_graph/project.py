"""Load a LookML project: find its files and work out which files each model includes.

The rules, and the Looker pages they come from, are in docs/designs/lookml-rules.md section 2.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from lkml_graph import deps
from lkml_graph.cache import ParseCache
from lkml_graph.manifest import (
    LOCK,
    MANIFEST,
    Dependency,
    Manifest,
    leaves_project,
    read_manifest,
)
from lkml_graph.model import Diagnostic, ProjectError, Severity
from lkml_graph.parser import DASHBOARD_ENDING, ListParam, Param, ParsedFile, parse_file

_MODEL_ENDING = ".model.lkml"


@dataclass(frozen=True)
class Model:
    """A model and every file it includes, in the order Looker adds them. Its own file is last.

    ``unordered`` lists the files whose place in that order Looker does not define, because a
    wildcard that matches several files led to them.
    """

    name: str
    file: str
    files: tuple[str, ...]
    unordered: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Project:
    """File names are relative to the project, or ``//name/path`` for imported projects.

    ``folders`` has the folder for each start of a name: ``""`` and ``//name/``.
    """

    models: tuple[Model, ...]
    files: dict[str, ParsedFile]
    diagnostics: tuple[Diagnostic, ...]
    has_manifest: bool = False
    folders: dict[str, Path] = field(default_factory=dict)


class MissingDependenciesError(ProjectError):
    """The project includes files from projects that are not on this computer."""

    def __init__(self, dependencies: tuple[Dependency, ...]) -> None:
        names = ", ".join(d.name for d in dependencies)
        super().__init__(f"Imported projects are missing: {names}. Run: lkml-graph deps")
        self.dependencies = dependencies


@dataclass(frozen=True)
class Version:
    """How to load one side of a comparison (docs/designs/diff.md section 1).

    ``checkout`` is the folder of the user when the project was copied from a commit. ``only`` are
    the files that count. ``readable`` are the files of the other side: they take the place of files
    with the same name that cannot be parsed, so that their content does not look deleted.
    """

    checkout: Path | None = None
    only: frozenset[str] | None = None
    readable: dict[str, ParsedFile] = field(default_factory=dict)


def load_project(
    root: Path, cache: ParseCache | None = None, version: Version | None = None
) -> Project:
    """Load the project at ``root``. Problems in its LookML become diagnostics.

    The caller saves the ``cache``.

    Raises ProjectError when the project as a whole cannot be loaded.
    """
    if not root.is_dir():
        raise ProjectError(f"Project folder does not exist: {root}")
    return _Loader(root, cache, version or Version()).load()


def find_project(start: Path) -> Path:
    """The nearest folder with a manifest, else the git repository, else ``start`` itself."""
    folders = [start, *start.parents]
    for marker in (MANIFEST, ".git"):
        for folder in folders:
            if (folder / marker).exists():
                return folder
    return start


def install_dependencies(root: Path) -> tuple[list[str], list[Diagnostic]]:
    """Download every imported project that is needed.

    Returns the names of the new ones, and why a manifest or lock file could not be read.
    """
    installed: list[str] = []
    while True:
        try:
            project = load_project(root)
        except MissingDependenciesError as missing:
            # A downloaded project can import others, so load again until nothing is missing
            for dependency in missing.dependencies:
                deps.download(dependency)
                installed.append(dependency.name)
        else:
            manifests = {start + name for start in project.folders for name in (MANIFEST, LOCK)}
            unread = [
                d for d in project.diagnostics if d.code == "LKML-E001" and d.file in manifests
            ]
            return installed, unread


@dataclass(frozen=True)
class _Source:
    """One project folder: the scanned project (prefix ``""``) or an imported one."""

    prefix: str
    root: Path
    paths: tuple[str, ...]
    manifest: Manifest


@dataclass(frozen=True)
class _File:
    source: _Source = field(repr=False)
    path: str

    @property
    def name(self) -> str:
        return self.source.prefix + self.path

    @property
    def is_old_format(self) -> bool:
        """Views, explores and models in YAML, which Looker used before LookML had braces."""
        return self.path.endswith(".lookml") and not self.path.endswith(DASHBOARD_ENDING)


@dataclass(frozen=True)
class _Include:
    target: _File
    line: int
    is_wildcard: bool
    is_unordered: bool


class _IncludeError(Exception):
    pass


class _Loader:
    def __init__(self, root: Path, cache: ParseCache | None, version: Version) -> None:
        self.root = root
        self.version = version
        self.parse_file = cache.parse_file if cache else parse_file
        self.sources: dict[Path, _Source] = {}
        self.parsed: dict[str, ParsedFile] = {}
        self.includes: dict[str, list[_Include]] = {}
        self.diagnostics: set[Diagnostic] = set()
        self.missing: dict[str, Dependency] = {}

    def load(self) -> Project:
        source = self._add_source("", self.root)
        files = [_File(source, path) for path in source.paths]
        for file in files:
            if not file.is_old_format:
                self._parse(file)
        if source.manifest.readable is False:
            self._parse(_File(source, source.manifest.broken))

        models: list[Model] = []
        for file in files:
            if file.path.endswith(_MODEL_ENDING):
                name = file.path.rsplit("/", 1)[-1].removesuffix(_MODEL_ENDING)
                if any(m.name == name for m in models):
                    self._report("LKML-E003", file.name, 1, f"Model '{name}' is defined twice")
                models.append(Model(name, file.name, *self._collect(file)))
        # A broken manifest of an imported project shows where it is used, but a link is reported
        for imported in self.sources.values():
            if leaves_project(imported.root, imported.manifest.broken):
                self._parse(_File(imported, imported.manifest.broken))
        if self.missing:
            raise MissingDependenciesError(tuple(self.missing.values()))

        used = {name for model in models for name in model.files}
        for file in files:
            if file.name not in used and not file.is_old_format:
                self._report("LKML-I002", file.name, 1, "No model includes this file")
        ordered = sorted(self.diagnostics, key=lambda d: (d.file, d.line, d.code, d.message))
        return Project(
            tuple(sorted(models, key=lambda m: m.name)),
            self.parsed,
            tuple(ordered),
            (self.root / MANIFEST).is_file(),
            {source.prefix: source.root for source in self.sources.values()},
        )

    def _collect(self, model: _File) -> tuple[tuple[str, ...], frozenset[str]]:
        """Files of one model, depth first, and which of them have no defined order.

        Uses its own stack: include chains can be long."""
        done: dict[str, None] = {}
        entered = {model.name}
        unordered: set[str] = set()
        stack = [(model, iter(self._includes(model)))]
        while stack:
            file, includes = stack[-1]
            include = next(includes, None)
            if include is None:
                stack.pop()
                done[file.name] = None
            elif include.target.name not in entered:
                entered.add(include.target.name)
                if include.is_unordered or file.name in unordered:
                    unordered.add(include.target.name)
                stack.append((include.target, iter(self._includes(include.target))))
            elif include.target.name not in done and not include.is_wildcard:
                message = f"Circular include of '{include.target.name}'"
                self._report("LKML-W004", file.name, include.line, message)
        return tuple(done), frozenset(unordered)

    def _includes(self, file: _File) -> list[_Include]:
        if file.name not in self.includes:
            self.includes[file.name] = list(self._read_includes(file))
        return self.includes[file.name]

    def _read_includes(self, file: _File) -> Iterator[_Include]:
        if file.path.endswith(DASHBOARD_ENDING):
            self._parse(file)
            return
        for item in self._parse(file).items:
            if item.key != "include":
                continue
            line = item.start_line
            try:
                if not isinstance(item, Param):
                    kind = "a list" if isinstance(item, ListParam) else "a block"
                    raise _IncludeError(f"include must be one quoted path, not {kind}")
                targets = self._resolve(file, item.value)
            except _IncludeError as error:
                self._report("LKML-E002", file.name, line, str(error))
                continue
            for target in targets:
                if not target.path.endswith(_MODEL_ENDING):
                    yield _Include(target, line, "*" in item.value, len(targets) > 1)
                elif target != file:
                    message = f"Model file '{target.name}' cannot be included, so it is ignored"
                    self._report("LKML-W006", file.name, line, message)

    def _resolve(self, file: _File, pattern: str) -> list[_File]:
        source, path = file.source, pattern
        if pattern.startswith("//"):
            name, _, path = pattern[2:].partition("/")
            imported = self._import(source, name)
            if imported is None:
                return []  # load() raises for missing projects
            source = imported
        elif pattern.startswith("/"):
            path = pattern[1:]
        else:
            path = "/".join([*file.path.split("/")[:-1], pattern])
        matches = _compile(path, pattern)
        found = [_File(source, p) for p in source.paths if matches(p)]
        if not found:
            raise _IncludeError(f"include '{pattern}' does not match any file")
        return found

    def _import(self, source: _Source, name: str) -> _Source | None:
        if not source.manifest.readable:
            broken = source.manifest.broken
            raise _IncludeError(f"Cannot import '{name}' because {broken} has an error")
        dependency = source.manifest.dependencies.get(name)
        if dependency is None:
            raise _IncludeError(f"Imported project '{name}' is not listed in {MANIFEST}")
        folder = deps.locate(dependency, self.version.checkout or self.root)
        if folder is None:
            self.missing[name] = dependency
            return None
        prefix = f"//{name}/"
        if any(s.prefix == prefix and s.root != folder.resolve() for s in self.sources.values()):
            # Two projects can import different things under one name
            prefix = f"{source.prefix.rstrip('/')}{prefix}"
        return self._add_source(prefix, folder)

    def _add_source(self, prefix: str, root: Path) -> _Source:
        root = root.resolve()
        if root not in self.sources:
            paths = _find_files(root)
            if self.version.only is not None and not prefix:
                paths = tuple(path for path in paths if path in self.version.only)
            self.sources[root] = _Source(prefix, root, paths, read_manifest(root))
        return self.sources[root]

    def _parse(self, file: _File) -> ParsedFile:
        if file.name not in self.parsed:
            if file.is_old_format:
                message = "The old YAML format of LookML is not supported"
                error = Diagnostic("LKML-E001", Severity.ERROR, file.name, 1, message)
                parsed = ParsedFile(file.name, diagnostics=(error,))
            elif leaves_project(file.source.root, file.path):
                message = "A link that points outside the project is not read"
                error = Diagnostic("LKML-E001", Severity.ERROR, file.name, 1, message)
                parsed = ParsedFile(file.name, diagnostics=(error,))
            else:
                parsed = self.parse_file(file.source.root / file.path, file.source.root, file.name)
            self.diagnostics.update(parsed.diagnostics)
            if parsed.diagnostics:
                parsed = self.version.readable.get(file.name, parsed)
            self.parsed[file.name] = parsed
        return self.parsed[file.name]

    def _report(self, code: str, file: str, line: int, message: str) -> None:
        severity = {"E": Severity.ERROR, "W": Severity.WARNING, "I": Severity.INFO}[code[5]]
        self.diagnostics.add(Diagnostic(code, severity, file, line, message))


def _find_files(root: Path) -> tuple[str, ...]:
    """Every LookML file except the manifest, sorted. Hidden folders such as .git are skipped."""

    def stop(error: OSError) -> None:
        raise ProjectError(f"Cannot read folder {error.filename}: {error.strerror}")

    found: list[str] = []
    for folder, subfolders, names in os.walk(root, onerror=stop):
        subfolders[:] = [name for name in subfolders if not name.startswith(".")]
        relative = Path(folder).relative_to(root)
        found += [(relative / n).as_posix() for n in names if n.endswith((".lkml", ".lookml"))]
    return tuple(sorted(path for path in found if path not in (MANIFEST, LOCK)))


def _compile(path: str, pattern: str) -> Callable[[str], bool]:
    """A test for an include path, already relative to its project.

    Not a regular expression: with many "*", one can take forever."""
    parts: list[str] = []
    for part in path.split("/"):
        if part == "..":
            if not parts:
                raise _IncludeError(f"include '{pattern}' points outside the project")
            parts.pop()
        elif part not in ("", "."):
            parts.append(part)
    if not parts:
        raise _IncludeError(f"include '{pattern}' does not name a file")
    if any("**" in part and part != "**" for part in parts[:-1]) or "**" in parts[-1]:
        raise _IncludeError(f"include '{pattern}': '**' must be a whole folder name")
    return lambda file: _matches(parts, file.split("/"))


def _matches(parts: list[str], names: list[str]) -> bool:
    """``parts`` of an include against the folders and the name of a file."""
    *folders, name = names
    reached = {0}  # how many folders the parts so far can stand for
    for part in parts[:-1]:
        if part == "**":
            reached = set(range(min(reached), len(folders) + 1)) if reached else set()
        else:
            reached = {i + 1 for i in reached if i < len(folders) and _fits(part, folders[i])}
    return len(folders) in reached and any(
        _fits(parts[-1], name.removesuffix(ending))
        for ending in ("", ".lkml", ".lookml")
        if name.endswith(ending)
    )


def _fits(glob: str, name: str) -> bool:
    """Whether ``name`` is ``glob``, where "*" stands for any text."""
    first, *rest = glob.split("*")
    if not rest:
        return name == first
    *middle, last = rest
    end = len(name) - len(last)
    if not (name.startswith(first) and name.endswith(last)) or len(first) > end:
        return False
    at = len(first)
    for piece in middle:  # the earliest place leaves the most room for the next one
        at = name.find(piece, at, end)
        if at < 0:
            return False
        at += len(piece)
    return True
