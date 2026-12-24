"""Types shared by every stage of the engine."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Severity(str, Enum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


@dataclass(frozen=True)
class Diagnostic:
    """A problem found in the project. Codes are listed in docs/designs/lookml-rules.md."""

    code: str
    severity: Severity
    file: str
    line: int
    message: str


class ProjectError(Exception):
    """The project cannot be loaded at all. The CLI exits with code 3 (docs/designs/commands.md)."""
