"""Read LookML files from a commit. Nothing here changes the repository of the user."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from urllib.parse import quote

from lkml_lineage.deps import REPOSITORY_VARIABLES, git_program
from lkml_lineage.model import ProjectError

_ENDINGS = (".lkml", ".lookml")
_LINK = "120000"
# https://host/owner/name, ssh://git@host/owner/name and git@host:owner/name
_REMOTE = re.compile(
    r"(?:(?:https|ssh)://(?:[^/@]*@)?|[\w.-]+@)([\w.-]+)(?::\d+/|[:/])([\w.-]+/[\w.-]+?)(?:\.git)?/?"
)


class Repository:
    """The git repository that contains the folder ``root``."""

    def __init__(self, root: Path) -> None:
        self.root = root
        if not root.is_dir():
            raise ProjectError(f"Project folder does not exist: {root}")
        if self._run("rev-parse", "--is-inside-work-tree") is None:
            raise ProjectError(f"{root} is not in a git repository")

    def commit(self, ref: str) -> str:
        """The full SHA of a branch, tag or commit."""
        found = None
        if not ref.startswith("-"):  # git would read it as an option
            found = self._run("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
        if found is None:
            raise ProjectError(f"'{ref}' is not a branch, tag or commit in this repository")
        return found.decode().strip()

    def merge_base(self, base: str, head: str) -> str:
        found = self._run("merge-base", base, head)
        if found is None:
            raise ProjectError(
                "The two versions have no common commit. If this is a shallow clone, "
                "fetch the whole history first (git fetch --unshallow)"
            )
        return found.decode().strip()

    def extract(self, commit: str, folder: Path) -> None:
        """Write the LookML files of the project at ``commit`` to ``folder``."""
        listing = self._run("ls-tree", "-r", "-z", commit)
        if listing is None:
            raise ProjectError(f"Cannot read the files of commit {commit}")
        files: list[tuple[str, str]] = []
        for line in listing.decode(errors="surrogateescape").split("\0"):
            details, _, path = line.partition("\t")
            if path.endswith(_ENDINGS) and not details.startswith(_LINK):
                files.append((details.split()[2], path))
        request = "".join(f"{blob}\n" for blob, _ in files).encode()
        content = self._run("cat-file", "--batch", data=request)
        if content is None:
            raise ProjectError(f"Cannot read the files of commit {commit}")
        at = 0
        for _, path in files:
            end = content.index(b"\n", at)
            size = int(content[at:end].split()[2])
            target = folder.joinpath(*path.split("/"))
            # Windows reads "\\" as a folder separator, so "..\\" would leave the folder
            if "\\" in path or ".." in path.split("/") or not target.is_relative_to(folder):
                raise ProjectError(f"Commit {commit} contains an unsafe path: {path}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content[end + 1 : end + 1 + size])
            at = end + size + 2

    def files_on_disk(self) -> frozenset[str]:
        """Files that are in git or could be added to it, so not the ignored ones."""
        found = self._run("ls-files", "--cached", "--others", "--exclude-standard", "-z")
        if found is None:
            raise ProjectError("Cannot list the files of the repository")
        return frozenset(found.decode(errors="surrogateescape").split("\0"))

    def uncommitted(self) -> list[str]:
        """LookML files that differ from the last commit."""
        changed = self._run("diff", "--name-only", "--relative", "-z", "HEAD") or b""
        new = self._run("ls-files", "--others", "--exclude-standard", "-z") or b""
        names = (changed + new).decode(errors="surrogateescape").split("\0")
        return sorted(name for name in names if name.endswith(_ENDINGS))

    def branches(self) -> list[str]:
        """Local branches, then the ones of a remote, such as ``origin/main``."""
        form = "--format=%(refname:short)%09%(symref)"
        found = self._run("for-each-ref", form, "refs/heads", "refs/remotes") or b""
        lines = (line.partition("\t") for line in found.decode().splitlines())
        return [name for name, _, other_name_of in lines if not other_name_of]

    def default_branch(self) -> str | None:
        """What git knows as the main branch of ``origin``, else a branch ``main`` or ``master``."""
        found = self._run("symbolic-ref", "--short", "refs/remotes/origin/HEAD")
        branches = self.branches()
        names = [found.decode().strip()] if found else []
        return next((name for name in [*names, "main", "master"] if name in branches), None)

    def branch(self) -> str:
        return (self._run("rev-parse", "--abbrev-ref", "HEAD") or b"HEAD").decode().strip()

    def web_address(self) -> str | None:
        """Where GitHub shows the project folder, without a commit: ``.../blob/{commit}/sub/``."""
        remote = self._run("remote", "get-url", "origin")
        found = _REMOTE.fullmatch(remote.decode().strip()) if remote else None
        if found is None or "github" not in found[1].split(".")[:-1]:
            return None
        folder = (self._run("rev-parse", "--show-prefix") or b"").decode().strip()
        return f"https://{found[1]}/{found[2]}/blob/{{commit}}/{quote(folder)}"

    def _run(self, *args: str, data: bytes | None = None) -> bytes | None:
        """The output, or None when git reports an error."""
        env = {k: v for k, v in os.environ.items() if k not in REPOSITORY_VARIABLES}
        env["GIT_OPTIONAL_LOCKS"] = "0"
        # The config of a repository can name a program that "diff" and "ls-files" would run
        command = [git_program(), "-c", "core.fsmonitor=false", *args]
        try:
            result = subprocess.run(
                command, cwd=self.root, env=env, input=data, capture_output=True, check=False
            )
        except FileNotFoundError as error:
            raise ProjectError("git is not installed or not on PATH") from error
        return result.stdout if result.returncode == 0 else None
