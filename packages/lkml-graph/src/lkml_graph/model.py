"""Types shared by every stage of the engine."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum

# Control characters, and those that break or reorder a line on screen
_UNPRINTABLE = re.compile(
    r"[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u2028\u2029\u202a-\u202e\u2066-\u2069]"
)


def printable(text: str) -> str:
    """One line that is safe to show. Text from a project must not control the terminal."""
    return _UNPRINTABLE.sub(lambda match: repr(match[0])[1:-1], text)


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
