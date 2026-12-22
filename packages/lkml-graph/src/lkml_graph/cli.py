"""Command line entry point. Commands are added milestone by milestone (see the specs)."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from lkml_graph import __version__, deps
from lkml_graph.manifest import MANIFEST
from lkml_graph.model import ProjectError
from lkml_graph.project import install_dependencies

EXIT_OK = 0
EXIT_PROJECT_ERROR = 3


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lkml-graph",
        description="Lineage, ERD and impact analysis for LookML.",
    )
    parser.add_argument("--version", action="version", version=f"lkml-graph {__version__}")
    commands = parser.add_subparsers(dest="command", metavar="COMMAND")

    deps_parser = commands.add_parser(
        "deps",
        help="download the projects that manifest.lkml imports",
        description="Download the projects that manifest.lkml imports, at the commits recorded "
        "in manifest_lock.lkml, using your own git access.",
    )
    deps_parser.add_argument("-p", "--project", type=Path, metavar="DIR", help="project folder")
    deps_parser.add_argument(
        "--local",
        type=_name_and_path,
        action="append",
        default=[],
        metavar="NAME=PATH",
        help="folder of an imported local project (can be repeated)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return the process exit code (see docs/specs/03)."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return EXIT_OK
    try:
        return _run_deps(args.project or find_project(Path.cwd()), args.local)
    except ProjectError as error:
        _log(f"error: {error}")
        return EXIT_PROJECT_ERROR


def find_project(start: Path) -> Path:
    """The nearest folder with a manifest, else the git repository, else ``start`` itself."""
    folders = [start, *start.parents]
    for marker in (MANIFEST, ".git"):
        for folder in folders:
            if (folder / marker).exists():
                return folder
    return start


def _run_deps(root: Path, local: list[tuple[str, Path]]) -> int:
    _log(f"Project: {root}")
    for name, folder in local:
        deps.set_local_folder(root, name, folder)
    installed = install_dependencies(root)
    for name in installed:
        _log(f"Downloaded {name}")
    if not installed:
        _log("Nothing to download")
    return EXIT_OK


def _name_and_path(value: str) -> tuple[str, Path]:
    name, separator, path = value.partition("=")
    if not (name and separator and path):
        raise argparse.ArgumentTypeError("expected NAME=PATH")
    return name, Path(path).expanduser()


def _log(message: str) -> None:
    # stdout is for data only (docs/specs/03)
    print(message, file=sys.stderr)
