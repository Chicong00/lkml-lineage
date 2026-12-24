"""Command line entry point. Commands are added milestone by milestone (see the specs)."""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

from lkml_graph import __version__, deps
from lkml_graph.cache import ParseCache
from lkml_graph.graph import Graph, build_graph, to_json
from lkml_graph.manifest import MANIFEST
from lkml_graph.model import ProjectError, Severity
from lkml_graph.project import install_dependencies, load_project

EXIT_OK = 0
EXIT_PROJECT_ERROR = 3
EXIT_STRICT = 4


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lkml-graph",
        description="Lineage, ERD and impact analysis for LookML.",
    )
    parser.add_argument("--version", action="version", version=f"lkml-graph {__version__}")
    commands = parser.add_subparsers(dest="command", metavar="COMMAND")

    scan_parser = commands.add_parser(
        "scan",
        help="build the graph of a project",
        description="Build the graph of a project and list the problems found.",
    )
    scan_parser.add_argument("-p", "--project", type=Path, metavar="DIR", help="project folder")
    scan_parser.add_argument(
        "-o", "--out", metavar="FILE", help="write the graph as JSON ('-' for standard output)"
    )
    scan_parser.add_argument(
        "--strict", action="store_true", help="exit with code 4 if there are errors"
    )
    scan_parser.add_argument(
        "--no-cache", action="store_true", help="read every file again, and do not store anything"
    )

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
        root = args.project or find_project(Path.cwd())
        if args.command == "scan":
            return _run_scan(root, args.out, args.strict, use_cache=not args.no_cache)
        return _run_deps(root, args.local)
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


def _run_scan(root: Path, out: str | None, strict: bool, *, use_cache: bool) -> int:
    _log(f"Project: {root}")
    cache = ParseCache(root) if use_cache else None
    project = load_project(root, cache)
    if cache and (reason := cache.save()):
        _log(f"warning: the cache was not saved ({reason}). The next scan will not be faster")
    if not project.files:
        raise ProjectError(f"No LookML files found in {root}")
    graph = build_graph(project)
    if out == "-":
        # Bytes, so that Windows does not change the line endings or the encoding
        sys.stdout.flush()
        sys.stdout.buffer.write(to_json(graph).encode())
        sys.stdout.buffer.flush()
    else:
        if out:
            try:
                Path(out).write_bytes(to_json(graph).encode())
            except OSError as error:
                raise ProjectError(f"Cannot write {out}: {error.strerror}") from error
            _log(f"Wrote {out}")
        _print_summary(graph)
    failed = any(d.severity is Severity.ERROR for d in graph.diagnostics)
    return EXIT_STRICT if strict and failed else EXIT_OK


def _print_summary(graph: Graph) -> None:
    for d in graph.diagnostics:
        print(f"{d.file}:{d.line}: {d.severity.value} {d.code}: {d.message}")
    for title, kinds in (
        ("Nodes", Counter(node.kind for node in graph.nodes)),
        ("Links", Counter(edge.kind for edge in graph.edges)),
        ("Problems", Counter(d.severity.value for d in graph.diagnostics)),
    ):
        details = ", ".join(f"{count} {kind}" for kind, count in sorted(kinds.items()))
        print(f"{title}: {sum(kinds.values())}" + (f" ({details})" if details else ""))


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
