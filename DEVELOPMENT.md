# Developing lkml-graph

For working on lkml-graph itself. How it's designed is in [docs/designs](docs/README.md#designs); start with the [graph](docs/designs/graph.md).

## Prerequisites

- [uv](https://docs.astral.sh/uv/getting-started/installation/). It also installs Python, 3.10 or newer.
- Git.

Then, once, in the root of the repo:

```sh
uv sync --all-packages
```

## Running it

```sh
uv run lkml-graph scan --project <folder of a LookML project>
```

## Checks

CI runs these on Windows, macOS and Linux for every pull request:

```sh
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run lkml-graph --version
```

The tests are not in the repository yet. In your pull request, describe how you checked the change.

## Where things are

All code is in `packages/lkml-graph/src/lkml_graph/`, in the order a scan uses it:

| Module | Does |
|---|---|
| `parser.py`, `cache.py` | Read one LookML file, with line numbers, and remember the result |
| `manifest.py`, `deps.py`, `project.py` | Imported projects, and which files each model includes |
| `resolve.py` | `extends` and refinements |
| `fields.py`, `references.py`, `liquid.py` | Which fields exist, and which names the code mentions |
| `graph.py` | Nodes, links and problems |
| `definition.py`, `git.py`, `diff.py` | Compare two versions |
| `report.py`, `markdown.py`, `cli.py` | Output and the command line |
| `looker_rules.py` | Every fixed list of Looker keywords, with the page that defines it |
