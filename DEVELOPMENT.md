# Developing lkml-graph

For working on lkml-graph itself. How it's designed is in [docs/designs](docs/README.md#designs); start with the [graph](docs/designs/graph.md).

## Prerequisites

- [uv](https://docs.astral.sh/uv/getting-started/installation/). It also installs Python, 3.10 or newer.
- Git.

Then, once, in the root of the repo:

```sh
uv sync --all-packages
```

On macOS, `No module named 'lkml_graph'` can mean that the files in `.venv` are marked as hidden: this happens in some folders, such as `Documents`, and Python skips hidden `.pth` files. Keep the environment somewhere else: set `UV_PROJECT_ENVIRONMENT`, for example to `~/.venvs/lkml-graph`, and run `uv sync --all-packages` again.

## Running it

```sh
uv run lkml-graph scan --project <folder of a LookML project>
```

To try the VS Code extension while you work on it, start VS Code with it. No build is needed:

```sh
code --extensionDevelopmentPath="$PWD/packages/vscode" <folder of a LookML project>
```

It uses the installed `lkml-graph`. To use your own version, put the path that `uv run which lkml-graph` prints (Windows: `uv run where lkml-graph`) in the setting `lkmlGraph.enginePath`. After a change, run **Developer: Reload Window**.

To build the file that people install, run this in `packages/vscode` with [Node.js](https://nodejs.org/). `files` in `package.json` says what goes into it:

```sh
npx @vscode/vsce package --no-dependencies
```

## Checks

CI runs these on Windows, macOS and Linux for every pull request:

```sh
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run lkml-graph --version
node --check packages/vscode/extension.js  # and the other .js files you changed
```

The tests are not in the repository yet. In your pull request, describe how you checked the change.

## Where things are

The engine is in `packages/lkml-graph/src/lkml_graph/`, in the order a scan uses it:

| Module | Does |
|---|---|
| `parser.py`, `cache.py` | Read one LookML or dashboard file, with line numbers, and remember the result |
| `manifest.py`, `deps.py`, `project.py` | Imported projects, and which files each model includes |
| `resolve.py` | `extends` and refinements |
| `fields.py`, `references.py`, `liquid.py` | Which fields exist, and which names the code mentions |
| `graph.py` | Nodes, links and problems |
| `definition.py`, `git.py`, `diff.py` | Compare two versions |
| `lineage.py`, `changes.py`, `serve.py` | The lineage of one object, the changes as a graph, and the questions of an editor |
| `versions.py` | Loads the two sides of a comparison |
| `report.py`, `markdown.py`, `show.py`, `cli.py` | Output and the command line |
| `looker_rules.py` | Every fixed list of Looker keywords, with the page that defines it |

The extension is in `packages/vscode/`:

| File | Does |
|---|---|
| `extension.js` | Follows the cursor and opens code |
| `engine.js` | Starts `lkml-graph serve` and asks it questions |
| `media/layout.js`, `media/view.js` | Place and draw the boxes |
