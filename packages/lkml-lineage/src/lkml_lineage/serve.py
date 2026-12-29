"""Answer the questions of an editor.

JSON-RPC 2.0, with the ``Content-Length`` headers of the Language Server Protocol.
"""

from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path
from typing import Any, BinaryIO

from lkml_lineage import __version__
from lkml_lineage.cache import ParseCache
from lkml_lineage.changes import ChangedItem, changes
from lkml_lineage.diff import compare
from lkml_lineage.git import Repository
from lkml_lineage.graph import Graph, Node, build_graph
from lkml_lineage.lineage import Arrow, lineage, nodes_at, search
from lkml_lineage.markdown import Links, to_markdown
from lkml_lineage.model import ProjectError
from lkml_lineage.project import Project, Version, find_project, load_project
from lkml_lineage.report import Rows, place
from lkml_lineage.resolve import Origin
from lkml_lineage.versions import load_base, load_both, load_disk, unreadable

PROTOCOL = 1
SEARCH_LIMIT = 12

UNKNOWN_METHOD, WRONG_PARAMS, INTERNAL, PROJECT = -32601, -32602, -32603, 1001


class _WrongParamsError(Exception):
    pass


def serve(source: BinaryIO, target: BinaryIO) -> None:
    """Answer until ``shutdown`` or the end of the input."""
    engine = _Engine()
    while (message := _read(source)) is not None:
        method, params = message.get("method"), message.get("params") or {}
        answer: dict[str, Any] = {"jsonrpc": "2.0", "id": message.get("id")}
        try:
            if method == "shutdown":
                answer["result"] = None
            elif method in engine.methods:
                answer["result"] = engine.methods[method](params)
            else:
                answer["error"] = _error(UNKNOWN_METHOD, f"Unknown method: {method}")
        except _WrongParamsError as error:
            answer["error"] = _error(WRONG_PARAMS, str(error))
        except ProjectError as error:
            answer["error"] = _error(PROJECT, str(error))
        except Exception as error:  # one failed question must not stop the engine
            traceback.print_exc(file=sys.stderr)
            answer["error"] = _error(INTERNAL, f"{type(error).__name__}: {error}")
        if "id" in message:
            body = json.dumps(answer).encode()
            target.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
            target.flush()
        if method == "shutdown":
            return


class _Engine:
    """Keeps one project in memory: the one of the file that was asked about last."""

    def __init__(self) -> None:
        self.methods = {
            "initialize": self._initialize,
            "graph/at": self._at,
            "graph/lineage": self._lineage,
            "graph/changes": self._changes,
            "graph/pullRequest": self._pull_request,
            "graph/search": self._search,
            "workspace/filesChanged": self._files_changed,
        }
        self.root: Path | None = None
        self.project: Project | None = None
        self.graph: Graph | None = None
        self.base: tuple[tuple[Path, str], Project, Graph] | None = None
        self.is_outdated = False
        self.version = 0

    def _initialize(self, params: dict[str, Any]) -> dict[str, Any]:
        if params.get("protocol") != PROTOCOL:
            raise _WrongParamsError(
                f"lkml-lineage {__version__} uses protocol {PROTOCOL}, and the editor uses "
                f"{params.get('protocol')}. Update both"
            )
        return {"protocol": PROTOCOL, "engine_version": __version__}

    def _files_changed(self, params: dict[str, Any]) -> None:
        self.is_outdated = True  # read again when the next question comes

    def _at(self, params: dict[str, Any]) -> dict[str, Any]:
        path, line = self._open(params), _get(params, "line", int)
        project, graph = self._load()
        name = _name(project, path)
        nodes = nodes_at(graph, name, line) if name else []
        message = None
        if not nodes and any(d.code == "LKML-I002" and d.file == name for d in graph.diagnostics):
            message = "No model includes this file"
        return {
            "ids": [node.id for node in nodes],
            "message": message,
            "unreadable": sorted(unreadable(project)),
            "version": self.version,
        }

    def _lineage(self, params: dict[str, Any]) -> dict[str, Any]:
        node_id = _get(params, "id", str)
        up, down = params.get("up"), params.get("down")
        if self.root is None:
            raise _WrongParamsError("Ask 'graph/at' first: it says which project to read")
        if any(depth is not None and type(depth) is not int for depth in (up, down)):
            raise _WrongParamsError("'up' and 'down' must be numbers, or null for no limit")
        opened = params.get("open") or []
        if type(opened) is not list or any(type(key) is not str for key in opened):
            raise _WrongParamsError("'open' must be a list of ids")
        project, graph = self._load()
        try:
            found = lineage(graph, node_id, up, down, opened=opened)
        except KeyError as error:
            raise _WrongParamsError(f"There is no object with the id {node_id}") from error
        names = {node.id: node.name for node in graph.nodes}
        return {
            "focus": node_id,
            "level": found.level,
            "nodes": [
                {
                    **_describe(project, item.node),
                    "uses": item.uses,
                    "used_by": item.used_by,
                    "hidden": item.hidden,
                }
                for item in found.items
            ],
            "arrows": [_arrow(arrow) for arrow in found.arrows],
            "explores": [{"id": key, "name": names[key]} for key in found.explores],
            "total": found.total,
            "version": self.version,
        }

    def _changes(self, params: dict[str, Any]) -> dict[str, Any]:
        """A problem with the base is not an error: the user can choose another one."""
        self._open(params)
        base, model = params.get("base"), params.get("model")
        if any(value is not None and type(value) is not str for value in (base, model)):
            raise _WrongParamsError("'base' and 'model' must be text or null")
        project, graph = self._load()
        answer: dict[str, Any] = {"base": base, "branches": [], "message": None}
        try:
            repository = Repository(project.folders[""])
            answer["branches"] = repository.branches()
            answer["base"] = base = base or repository.default_branch()
            if base is None:
                raise ProjectError("Choose the branch that your changes started from")
            commit = repository.merge_base(repository.commit(base), repository.commit("HEAD"))
            before, old, after, new = self._both(repository, commit, project, graph)
        except ProjectError as error:
            return {**answer, "message": str(error), "version": self.version}
        diff = compare(old, new)
        rows, found = Rows(diff), changes(diff, old, new, model)
        return {
            **answer,
            "commit": commit,
            "changed": len(rows.changed),
            "summary": rows.summary,
            "model": found.model,
            "models": [{"id": key, "name": diff.nodes[key].name} for key in found.models],
            "nodes": [_describe_changed(after, item) for item in found.items],
            "arrows": [_arrow(arrow) for arrow in found.arrows],
            "explores": [{"id": node.id, "name": node.name} for node in found.explores],
            "total": found.total,
            "statuses": found.statuses,
            "problems": [
                f"{d.file}:{d.line}: {d.message}" for d in diff.problems if d.code != "LKML-W001"
            ],
            "unreadable": sorted(unreadable(before) | unreadable(after)),
            "version": self.version,
        }

    def _pull_request(self, params: dict[str, Any]) -> dict[str, Any]:
        """The same text as ``lkml-lineage diff --format markdown``, which compares commits."""
        self._open(params)
        base = _get(params, "base", str)
        assert self.root is not None
        repository, cache = Repository(self.root), ParseCache(self.root)
        head = repository.commit("HEAD")
        start = repository.merge_base(repository.commit(base), head)
        before, after = load_both(repository, start, head, cache)
        cache.save()
        diff = compare(build_graph(before), build_graph(after))
        incomplete = sorted(unreadable(before) | unreadable(after))
        links = Links(repository.web_address(), start, head)
        return {
            "text": to_markdown(diff, (base, repository.branch()), links, incomplete),
            "uncommitted": repository.uncommitted(),
        }

    def _both(
        self, repository: Repository, commit: str, project: Project, graph: Graph
    ) -> tuple[Project, Graph, Project, Graph]:
        """The same two sides as ``lkml-lineage diff``. What is in memory is used when equal."""
        cache, key = ParseCache(repository.root), (repository.root, commit)
        if self.base is None or self.base[0] != key:
            before = load_base(repository, commit, cache)
            self.base = key, before, build_graph(before)
        _, before, old = self.base
        only = repository.files_on_disk()
        own = (name for name in project.files if not name.startswith("//"))
        if unreadable(project) or not only.issuperset(own):
            project = load_disk(repository, cache, before.files)
            graph = build_graph(project)
        if unreadable(before):
            before = load_base(repository, commit, cache, project.files)
            old = build_graph(before)
        cache.save()
        return before, old, project, graph

    def _search(self, params: dict[str, Any]) -> dict[str, Any]:
        self._open(params)
        words = _get(params, "text", str)
        _, graph = self._load()
        names = {node.id: node.name for node in graph.nodes}
        found = search(graph, words)
        return {
            "found": [
                {
                    "id": node.id,
                    "kind": node.kind,
                    "label": label,
                    "model": names.get(node.id.split(".", 1)[0], ""),
                    "origin": node.origin,
                }
                for node, label in found[:SEARCH_LIMIT]
            ],
            "total": len(found),
        }

    def _open(self, params: dict[str, Any]) -> Path:
        """Go to the project of the file."""
        path = Path(_get(params, "file", str)).resolve()
        if self.project is None or not _is_imported(self.project, path):
            root = find_project(path.parent)
            if root != self.root:
                self.root, self.project, self.graph = root, None, None
        return path

    def _load(self) -> tuple[Project, Graph]:
        if self.project and self.graph and not self.is_outdated:
            return self.project, self.graph
        assert self.root is not None
        cache = ParseCache(self.root)
        # A file that is half written keeps its last version, so its fields do not look deleted
        readable = self.project.files if self.project else {}
        project = load_project(self.root, cache, Version(readable=readable))
        cache.save()
        self.project, self.graph = project, build_graph(project)
        self.is_outdated = False
        self.version += 1
        return self.project, self.graph


def _describe(project: Project, node: Node) -> dict[str, Any]:
    return {
        "id": node.id,
        "kind": node.kind,
        "name": node.name,
        "parent": node.parent,
        "origin": node.origin,
        "type": node.attrs.get("type"),
        "primary_key": bool(node.attrs.get("primary_key")),
        "place": _place(project, node.locations[0]) if node.locations else None,
    }


def _describe_changed(project: Project, item: ChangedItem) -> dict[str, Any]:
    state = item.state
    is_deleted = state is not None and state.change == "deleted"
    return {
        **_describe(project, item.node),
        "place": None if is_deleted or not item.location else _place(project, item.location),
        "was": place(item.location) if is_deleted else None,
        "change": state.change if state else None,
        "parameters": state.parameters if state else (),
        "severity": state.severity if state else None,
    }


def _arrow(arrow: Arrow) -> dict[str, Any]:
    return {
        "source": arrow.source,
        "target": arrow.target,
        "kinds": arrow.kinds,
        "conditional": arrow.conditional,
        "only_displays": arrow.only_displays,
        "resolved": arrow.resolved,
    }


def _place(project: Project, origin: Origin) -> dict[str, Any]:
    start = max((p for p in project.folders if origin.file.startswith(p)), key=len)
    path = project.folders[start] / origin.file[len(start) :]
    return {"path": str(path), "line": origin.start_line}


def _name(project: Project, path: Path) -> str | None:
    """The name of a file in the project, or None when it is not part of it."""
    folders = [(start, f) for start, f in project.folders.items() if path.is_relative_to(f)]
    if not folders:
        return None
    start, folder = max(folders, key=lambda pair: len(pair[1].parts))
    return start + path.relative_to(folder).as_posix()


def _is_imported(project: Project, path: Path) -> bool:
    return (_name(project, path) or "").startswith("//")


def _get(params: dict[str, Any], key: str, expected: type) -> Any:
    value = params.get(key)
    if type(value) is not expected:
        raise _WrongParamsError(f"'{key}' is missing or is not a {expected.__name__}")
    return value


def _error(code: int, message: str) -> dict[str, Any]:
    return {"code": code, "message": message}


def _read(source: BinaryIO) -> dict[str, Any] | None:
    """The next message, or None at the end of the input."""
    size = 0
    while line := source.readline():
        if line.strip():
            name, _, value = line.decode("ascii").partition(":")
            if name.lower() == "content-length":
                size = int(value)
        elif size:
            message: dict[str, Any] = json.loads(source.read(size))
            return message
    return None
