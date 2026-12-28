from __future__ import annotations

import subprocess
import sys

import pytest

import lkml_graph
from lkml_graph.cli import main


def test_version_is_a_string() -> None:
    assert isinstance(lkml_graph.__version__, str)
    assert lkml_graph.__version__


def test_no_arguments_prints_help_and_succeeds(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert "usage: lkml-graph" in capsys.readouterr().out


def test_version_flag_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"lkml-graph {lkml_graph.__version__}"


def test_unknown_flag_exits_with_usage_error_code_two() -> None:
    # docs/designs/commands.md: exit code 2 means a usage error
    with pytest.raises(SystemExit) as exc:
        main(["--nope"])
    assert exc.value.code == 2


def test_module_entry_point_runs() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "lkml_graph", "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert result.stdout.startswith("lkml-graph ")
