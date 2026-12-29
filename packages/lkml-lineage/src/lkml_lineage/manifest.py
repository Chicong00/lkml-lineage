"""Read ``manifest.lkml`` and ``manifest_lock.lkml``: which projects this one imports."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from lkml_lineage.model import ProjectError
from lkml_lineage.parser import Block, parse_file

MANIFEST = "manifest.lkml"
LOCK = "manifest_lock.lkml"


@dataclass(frozen=True)
class LocalDependency:
    """A project on the same Looker instance. The manifest gives its name but no address."""

    name: str


@dataclass(frozen=True)
class RemoteDependency:
    """A project in another git repository. ``locked_*`` come from the lock file."""

    name: str
    url: str
    ref: str | None
    locked_url: str | None
    locked_ref: str | None

    def commit(self) -> str:
        """The exact commit Looker uses. Raises instead of choosing one when it is unclear."""
        pinned = self.ref if _is_commit(self.ref) else None
        if self.locked_ref is None:
            if pinned:
                return pinned
            raise ProjectError(
                f"The version of imported project '{self.name}' is unknown: {LOCK} has no entry "
                "for it. Click 'Update Dependencies' in the Looker IDE and commit the lock file."
            )
        if self.locked_url != self.url or (pinned and pinned != self.locked_ref):
            raise ProjectError(
                f"{MANIFEST} and {LOCK} disagree about imported project '{self.name}'. "
                "Click 'Update Dependencies' in the Looker IDE and commit the lock file."
            )
        if not _is_commit(self.locked_ref):
            raise ProjectError(
                f"{LOCK} does not give a full commit SHA for imported project '{self.name}'."
            )
        return self.locked_ref


Dependency = LocalDependency | RemoteDependency


@dataclass(frozen=True)
class Manifest:
    dependencies: dict[str, Dependency] = field(default_factory=dict)
    readable: bool = True
    broken: str = MANIFEST  # the file that could not be read, when not readable


def leaves_project(root: Path, name: str) -> bool:
    """Whether the file is a link to outside the project. ``root`` is a resolved folder.

    Such a link could lead to any file on this computer, also one that never ends.
    """
    return not Path(os.path.realpath(root / name)).is_relative_to(root)


def read_manifest(root: Path) -> Manifest:
    """Read the manifest of the project at ``root``. A project without one imports nothing."""
    if leaves_project(root, MANIFEST):
        return Manifest(readable=False)
    if not (root / MANIFEST).is_file():
        return Manifest()
    parsed = parse_file(root / MANIFEST, root)
    if parsed.diagnostics:
        return Manifest(readable=False)
    locked: dict[str, tuple[str | None, str | None]] = {}
    if leaves_project(root, LOCK):
        return Manifest(readable=False, broken=LOCK)
    if (root / LOCK).is_file():
        lock = parse_file(root / LOCK, root)
        if lock.diagnostics:
            raise ProjectError(f"Cannot read {LOCK}: {lock.diagnostics[0].message}")
        for block in _blocks(lock.items, "remote_dependency"):
            if block.name:
                locked[block.name] = (_text(block, "url"), _text(block, "ref"))

    dependencies: dict[str, Dependency] = {}
    for block in _blocks(parsed.items, "local_dependency"):
        name = _text(block, "project")
        if name:
            dependencies[name] = LocalDependency(name)
    for block in _blocks(parsed.items, "remote_dependency"):
        url = _text(block, "url")
        if block.name and url:
            locked_url, locked_ref = locked.get(block.name, (None, None))
            dependencies[block.name] = RemoteDependency(
                block.name, url, _text(block, "ref"), locked_url, locked_ref
            )
    return Manifest(dependencies)


def _blocks(items: tuple[object, ...], key: str) -> list[Block]:
    return [i for i in items if isinstance(i, Block) and i.key == key]


def _text(block: Block, key: str) -> str | None:
    param = block.param(key)
    return param.value if param else None


def _is_commit(ref: str | None) -> bool:
    return ref is not None and re.fullmatch(r"[0-9a-f]{40}", ref) is not None
