"""Remember parsed files between scans, because parsing takes most of the time of a scan.

There is one cache file for each scanned project. It holds the parsed content of its LookML files
under the hash of their bytes, so a changed file is never taken from the cache. It is JSON and not
pickle, because loading a pickle that someone tampered with can run code.

A cache that is missing, damaged or from another version is ignored and written again.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

from lkml_lineage import __version__, parser
from lkml_lineage.parser import Block, Item, ListParam, Param, ParsedFile


def cache_dir() -> Path:
    if override := os.environ.get("LKML_LINEAGE_CACHE_DIR"):
        return Path(override)
    if local_app_data := os.environ.get("LOCALAPPDATA"):
        return Path(local_app_data) / "lkml-lineage" / "cache"
    return Path.home() / ".cache" / "lkml-lineage"


class ParseCache:
    def __init__(self, root: Path) -> None:
        project = _hash(str(root.resolve()).encode())[:16]
        self.path = cache_dir() / "parsed" / f"{project}.json"
        self.version = _version()
        self.saved: dict[str, Any] = self._read()
        self.used: dict[str, Any] = {}

    def parse_file(self, path: Path, root: Path, name: str | None = None) -> ParsedFile:
        """The same as ``parser.parse_file``, but faster for a file that was seen before."""
        try:
            data = path.read_bytes()
        except OSError:
            return parser.parse_file(path, root, name)
        file = name or path.relative_to(root).as_posix()
        # The same text means something else in a dashboard
        key = _hash(data) + ("-dashboard" if file.endswith(parser.DASHBOARD_ENDING) else "")
        known = self.saved.get(key, self.used.get(key))
        if known is not None:
            self.used[key] = known
            return ParsedFile(file, tuple(_decode(item) for item in known))
        parsed = parser.parse_bytes(data, file)
        if not parsed.diagnostics:  # a file with an error is parsed again to report it
            self.used[key] = [_encode(item) for item in parsed.items]
        return parsed

    def save(self) -> str | None:
        """Keep only what this scan used. Returns the reason when it cannot be saved."""
        if self.used.keys() == self.saved.keys():
            return None
        body = json.dumps({"version": self.version, "files": self.used}, separators=(",", ":"))
        data = body.encode()
        temporary: Path | None = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            # Another scan can run at the same time, so the file is replaced in one step
            handle, name = tempfile.mkstemp(dir=self.path.parent, prefix="tmp-")
            temporary = Path(name)
            with os.fdopen(handle, "wb") as stream:
                stream.write(_hash(data).encode() + b"\n" + data)
            temporary.replace(self.path)
        except OSError as error:
            if temporary:
                temporary.unlink(missing_ok=True)
            return error.strerror or str(error)
        return None

    def _read(self) -> dict[str, Any]:
        try:
            checksum, _, data = self.path.read_bytes().partition(b"\n")
        except OSError:
            return {}
        if checksum != _hash(data).encode():
            return {}
        content = json.loads(data)
        files: dict[str, Any] = content["files"] if content["version"] == self.version else {}
        return files


def _version() -> str:
    """Changes whenever the same file could be parsed or stored differently."""
    try:
        code = [Path(module).read_bytes() for module in (__file__, parser.__file__)]
        return f"lkml {version('lkml')}, pyyaml {version('pyyaml')}, code {_hash(b''.join(code))}"
    except (OSError, PackageNotFoundError):  # packed into one program, without separate files
        return f"lkml-lineage {__version__}"


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# Items are stored as lists, which their length tells apart


def _encode(item: Item) -> list[Any]:
    lines = [item.start_line, item.end_line]
    if isinstance(item, Param):
        return [item.key, item.value, *lines]
    if isinstance(item, ListParam):
        return [item.key, item.values, [_encode(pair) for pair in item.pairs], *lines]
    return [item.key, item.name, [_encode(child) for child in item.items], *lines, None]


def _decode(data: list[Any]) -> Any:
    if len(data) == 4:
        return Param(*data)
    children = tuple([_decode(child) for child in data[2]])
    if len(data) == 5:
        return ListParam(data[0], tuple(data[1]), children, data[3], data[4])
    return Block(data[0], data[1], children, data[3], data[4])
