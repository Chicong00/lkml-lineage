"""Command line entry point. Commands are added milestone by milestone (see the specs)."""

from __future__ import annotations

import argparse
from collections.abc import Sequence

from lkml_graph import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lkml-graph",
        description="Lineage, ERD and impact analysis for LookML.",
    )
    parser.add_argument("--version", action="version", version=f"lkml-graph {__version__}")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return the process exit code (see docs/specs/03)."""
    parser = build_parser()
    parser.parse_args(argv)
    parser.print_help()
    return 0
