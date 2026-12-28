"""Command line entry point (docs/designs/commands.md)."""

from __future__ import annotations

import argparse
import io
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from lkml_graph import __version__, deps
from lkml_graph.cache import ParseCache
from lkml_graph.diff import RELATED, Diff, compare
from lkml_graph.diff import to_json as diff_to_json
from lkml_graph.git import Repository
from lkml_graph.graph import Graph, build_graph, to_json
from lkml_graph.lineage import lineage
from lkml_graph.markdown import Links, to_markdown
from lkml_graph.model import ProjectError, Severity, printable
from lkml_graph.project import (
    find_project,
    install_dependencies,
    load_project,
)
from lkml_graph.report import to_text
from lkml_graph.serve import serve
from lkml_graph.show import UnclearNameError, find
from lkml_graph.show import to_json as show_to_json
from lkml_graph.show import to_text as show_to_text
from lkml_graph.versions import load_both, unreadable

EXIT_OK = 0
EXIT_DIFF = 1
EXIT_USAGE = 2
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

    diff_parser = commands.add_parser(
        "diff",
        help="list what depends on your changes",
        description="Compare two versions of a project: what changed, what depends on it, and "
        "what is broken.",
    )
    diff_parser.add_argument("-p", "--project", type=Path, metavar="DIR", help="project folder")
    diff_parser.add_argument(
        "--base", required=True, metavar="REF", help="branch the changes started from, like main"
    )
    diff_parser.add_argument(
        "--head",
        metavar="REF",
        help="version with the changes (default: the files on disk, or HEAD for markdown)",
    )
    diff_parser.add_argument("--format", choices=("text", "json", "markdown"), default="text")
    diff_parser.add_argument("-o", "--out", metavar="FILE", help="write the result to a file")
    diff_parser.add_argument(
        "--depth", type=_positive, metavar="N", help="follow at most N links from a change"
    )
    diff_parser.add_argument(
        "--fail-on",
        choices=("none", "broken", "impacted", "changed"),
        default="none",
        help="exit with code 1 for broken links, also for affected objects, or for any change",
    )
    diff_parser.add_argument(
        "--no-cache", action="store_true", help="read every file again, and do not store anything"
    )

    show_parser = commands.add_parser(
        "show",
        help="list what an object uses and what uses it",
        description="List what a model, explore, view, field or dashboard uses, and what uses it.",
    )
    show_parser.add_argument(
        "name",
        nargs="+",
        metavar="NAME",
        help="the object, like orders.amount, view orders or explore orders",
    )
    show_parser.add_argument("-p", "--project", type=Path, metavar="DIR", help="project folder")
    show_parser.add_argument(
        "-m", "--model", metavar="MODEL", help="the model, when several have an object of this name"
    )
    show_parser.add_argument(
        "--depth", type=_positive, metavar="N", help="follow at most N links from the object"
    )
    show_parser.add_argument("--format", choices=("text", "json"), default="text")
    show_parser.add_argument(
        "--no-cache", action="store_true", help="read every file again, and do not store anything"
    )

    serve_parser = commands.add_parser(
        "serve",
        help="answer questions of an editor",
        description="Answer questions of an editor over standard input and output, until the "
        "input is closed. The VS Code extension starts this by itself.",
    )
    serve_parser.add_argument(
        "--stdio", action="store_true", required=True, help="use standard input and output"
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
    """Run the CLI and return the process exit code (see docs/designs/commands.md)."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if isinstance(sys.stdout, io.TextIOWrapper):
        # A Windows console cannot show every name
        sys.stdout.reconfigure(errors="backslashreplace")
    if args.command is None:
        parser.print_help()
        return EXIT_OK
    if args.command == "serve":
        serve(sys.stdin.buffer, sys.stdout.buffer)
        return EXIT_OK
    try:
        return _run(args.project or find_project(Path.cwd()), args)
    except UnclearNameError as error:
        print(f"error: {error}", file=sys.stderr)  # several lines, each already safe
        return EXIT_USAGE
    except ProjectError as error:
        _log(f"error: {error}")
        return EXIT_PROJECT_ERROR


def _run(root: Path, args: argparse.Namespace) -> int:
    if args.command == "scan":
        return _run_scan(root, args.out, args.strict, use_cache=not args.no_cache)
    if args.command == "diff":
        return _run_diff(root, args)
    if args.command == "show":
        return _run_show(root, args)
    return _run_deps(root, args.local)


def _run_scan(root: Path, out: str | None, strict: bool, *, use_cache: bool) -> int:
    _log(f"Project: {root}")
    cache = ParseCache(root) if use_cache else None
    project = load_project(root, cache)
    if cache and (reason := cache.save()):
        _log(f"warning: the cache was not saved ({reason}). The next scan will not be faster")
    if not project.files:
        raise ProjectError(f"No LookML files found in {root}")
    graph = build_graph(project)
    if out:
        _write(out, to_json(graph))
    if out != "-":
        _print_summary(graph)
    failed = any(d.severity is Severity.ERROR for d in graph.diagnostics)
    return EXIT_STRICT if strict and failed else EXIT_OK


def _run_diff(root: Path, args: argparse.Namespace) -> int:
    _log(f"Project: {root}")
    repository = Repository(root)
    if args.format == "markdown" and not args.head:
        args.head = "HEAD"
        for file in repository.uncommitted():
            _log(f"warning: {file} has changes that are not committed, so they are left out")
    base = repository.commit(args.base)
    head = repository.commit(args.head or "HEAD")
    start = repository.merge_base(base, head)
    cache = None if args.no_cache else ParseCache(root)
    before, after = load_both(repository, start, head if args.head else None, cache)
    if cache and (reason := cache.save()):
        _log(f"warning: the cache was not saved ({reason}). The next run will not be faster")
    if not before.files and not after.files:
        raise ProjectError(f"No LookML files found in {root}")
    incomplete = sorted(unreadable(before) | unreadable(after))
    diff = compare(build_graph(before), build_graph(after), args.depth)

    shown = f"{args.head} ({head[:10]})" if args.head else "the files on disk"
    notes = [f"Compared {shown} with {start[:10]}, where it left {args.base}."]
    for file in incomplete:
        note = f"INCOMPLETE: {file} cannot be read, so changes in it are missing here."
        notes.append(note)
        _log(f"warning: {note}")
    if args.format == "json":
        about: dict[str, Any] = {
            "tool_version": __version__,
            "base": {"ref": args.base, "commit": start},
            "head": {"ref": args.head, "commit": head if args.head else None},
            "complete": not incomplete,
            "unreadable": incomplete,
        }
        _write(args.out or "-", diff_to_json(diff, about))
    elif args.format == "markdown":
        links = Links(repository.web_address(), start, head)
        branch = repository.branch() if args.head == "HEAD" else args.head
        _write(args.out or "-", to_markdown(diff, (args.base, branch), links, incomplete))
    elif args.out:
        _write(args.out, to_text(diff, notes))
    else:
        print(to_text(diff, notes), end="")
    return EXIT_DIFF if _fails(diff, args.fail_on) else EXIT_OK


def _run_show(root: Path, args: argparse.Namespace) -> int:
    _log(f"Project: {root}")
    cache = None if args.no_cache else ParseCache(root)
    project = load_project(root, cache)
    if cache and (reason := cache.save()):
        _log(f"warning: the cache was not saved ({reason}). The next run will not be faster")
    if not project.files:
        raise ProjectError(f"No LookML files found in {root}")
    for file in sorted(unreadable(project)):
        _log(f"warning: INCOMPLETE: {file} cannot be read, so what is in it is missing here.")
    graph = build_graph(project)
    node = find(graph, " ".join(args.name), args.model)
    if args.format == "json":
        found = lineage(graph, node.id, args.depth, args.depth, limit=len(graph.nodes))
        _write("-", show_to_json(graph, found))
    else:
        found = lineage(graph, node.id, args.depth, args.depth)
        print(show_to_text(graph, found), end="")
    return EXIT_OK


def _fails(diff: Diff, level: str) -> bool:
    impacted = any(impact.severity != RELATED for impact in diff.impacts)
    return (
        (level != "none" and bool(diff.broken))
        or (level in ("impacted", "changed") and impacted)
        or (level == "changed" and bool(diff.changes))
    )


def _write(out: str, text: str) -> None:
    # Bytes, so that Windows does not change the line endings or the encoding
    if out == "-":
        sys.stdout.flush()
        sys.stdout.buffer.write(text.encode())
        sys.stdout.buffer.flush()
        return
    try:
        Path(out).write_bytes(text.encode())
    except OSError as error:
        raise ProjectError(f"Cannot write {out}: {error.strerror}") from error
    _log(f"Wrote {out}")


def _print_summary(graph: Graph) -> None:
    for d in graph.diagnostics:
        print(printable(f"{d.file}:{d.line}: {d.severity.value} {d.code}: {d.message}"))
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
    installed, unread = install_dependencies(root)
    for name in installed:
        _log(f"Downloaded {name}")
    for problem in unread:
        _log(
            f"warning: {problem.file} was not read, so what it imports is not downloaded: "
            f"{problem.message}"
        )
    if not installed and not unread:
        _log("Nothing to download")
    return EXIT_OK


def _positive(value: str) -> int:
    if not value.isdecimal() or int(value) < 1:
        raise argparse.ArgumentTypeError("expected a number from 1")
    return int(value)


def _name_and_path(value: str) -> tuple[str, Path]:
    name, separator, path = value.partition("=")
    if not (name and separator and path):
        raise argparse.ArgumentTypeError("expected NAME=PATH")
    return name, Path(path).expanduser()


def _log(message: str) -> None:
    # stdout is for data only (docs/designs/commands.md)
    # One line: a name in the message cannot start another one
    print(printable(message), file=sys.stderr)
