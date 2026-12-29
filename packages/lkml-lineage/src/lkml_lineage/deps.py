"""Find and download imported projects. Downloading is the only code that uses the network.

Downloads live in the user-level cache under their address and commit, so a changed lock file
simply points to a folder that does not exist yet, and nothing can be out of date.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from lkml_lineage.cache import cache_dir
from lkml_lineage.manifest import Dependency, LocalDependency, RemoteDependency
from lkml_lineage.model import ProjectError

# The address comes from the repository being scanned, and some git transports (ext::) run
# commands. These are also the only ones Looker accepts.
ALLOWED_PROTOCOLS = "https:ssh"
_ALLOWED_URL = re.compile(r"(https://|ssh://)[^\s-]\S*|[\w.][\w.-]*@[\w.][\w.-]*:[^\s-]\S*")


def locate(dependency: Dependency, root: Path) -> Path | None:
    """Folder of an imported project, or None when ``lkml-lineage deps`` has to run first.

    ``root`` is the project being scanned: local folders are remembered per scanned project.
    """
    if isinstance(dependency, LocalDependency):
        folder = _read_local_folders().get(_root_key(root), {}).get(dependency.name)
        path = Path(folder) if folder else None
    else:
        path = _checkout(dependency)
    return path if path and path.is_dir() else None


def set_local_folder(root: Path, name: str, folder: Path) -> None:
    """Remember where the user keeps the local project ``name``."""
    if not folder.is_dir():
        raise ProjectError(f"Folder for '{name}' does not exist: {folder}")
    folders = _read_local_folders()
    folders.setdefault(_root_key(root), {})[name] = str(folder.resolve())
    target = _local_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(folders, indent=2, sort_keys=True), encoding="utf-8")
    temporary.replace(target)


def download(dependency: Dependency) -> None:
    """Download a remote project at its locked commit."""
    if isinstance(dependency, LocalDependency):
        raise ProjectError(
            f"'{dependency.name}' is a local project, so the manifest has no address for it. "
            f"Run: lkml-lineage deps --local {dependency.name}=PATH_TO_ITS_FOLDER"
        )
    commit, target = dependency.commit(), _checkout(dependency)
    if not _ALLOWED_URL.fullmatch(dependency.url):
        raise ProjectError(
            f"The address of imported project '{dependency.name}' is not supported. "
            "Looker accepts https://, ssh:// and user@host:path."
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(dir=target.parent, prefix="tmp-"))
    try:
        _git(dependency, temporary, "init", "--quiet")
        try:
            _git(dependency, temporary, "fetch", "--quiet", "--depth=1", dependency.url, commit)
        except ProjectError:
            # Not every server lets clients ask for a single commit
            refs = ["+refs/heads/*:refs/remotes/origin/*", "+refs/tags/*:refs/tags/*"]
            _git(dependency, temporary, "fetch", "--quiet", dependency.url, *refs)
        _git(dependency, temporary, "checkout", "--quiet", "--detach", commit)
        temporary.rename(target)
    finally:
        _remove(temporary)


def _remove(folder: Path) -> None:
    # Git marks its files read-only, and Windows refuses to delete those
    for path in folder.rglob("*"):
        path.chmod(0o700)
    shutil.rmtree(folder, ignore_errors=True)


def _checkout(dependency: RemoteDependency) -> Path:
    address = hashlib.sha256(dependency.url.encode()).hexdigest()[:16]
    return cache_dir() / "deps" / address / dependency.commit()


def _git(dependency: RemoteDependency, folder: Path, *args: str) -> None:
    # A git hook that calls us sets GIT_DIR and friends, which would redirect these commands
    env = {k: v for k, v in os.environ.items() if k not in REPOSITORY_VARIABLES}
    env["GIT_ALLOW_PROTOCOL"] = ALLOWED_PROTOCOLS
    # Links in a downloaded repository could point at any file on this computer
    options = ["-c", "core.symlinks=false", "-c", f"core.hooksPath={os.devnull}"]
    try:
        result = subprocess.run(
            [git_program(), *options, *args],
            cwd=folder,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
            check=False,
        )
    except FileNotFoundError as error:
        raise ProjectError("git is not installed or not on PATH") from error
    if result.returncode != 0:
        # The address may contain a token
        lines = result.stderr.strip().replace(dependency.url, "<address>")
        reason = "; ".join(lines.splitlines())
        raise ProjectError(f"Cannot download imported project '{dependency.name}': {reason}")


REPOSITORY_VARIABLES = {
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_COMMON_DIR",
}


def git_program() -> str:
    """Windows also looks for a program in the current folder, which can be the project."""
    return _git_on_path(os.environ.get("PATH", "")) if os.name == "nt" else "git"


def _git_on_path(path: str) -> str:
    for entry in path.split(os.pathsep):
        program = Path(entry.strip('"')) / "git.exe"
        if program.is_absolute() and program.is_file():
            return str(program)
    raise ProjectError("git is not installed or not on PATH")


def _local_file() -> Path:
    return cache_dir() / "deps" / "local.json"


def _root_key(root: Path) -> str:
    return str(root.resolve())


def _read_local_folders() -> dict[str, dict[str, str]]:
    try:
        folders: dict[str, dict[str, str]] = json.loads(_local_file().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except ValueError as error:
        raise ProjectError(f"Cannot read {_local_file()}. Delete it and run deps again.") from error
    return folders
