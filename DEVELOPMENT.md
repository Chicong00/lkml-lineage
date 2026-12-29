# Developing lkml-lineage

## Set up

You need Git and [uv](https://docs.astral.sh/uv/getting-started/installation/), which also installs Python (3.10 or newer). The extension needs [Node.js](https://nodejs.org/) 22 or newer. In the root of the repo:

```sh
uv sync --all-packages
```

On macOS, `No module named 'lkml_lineage'` can mean that the files in `.venv` are marked as hidden, which happens in some folders, such as `Documents`. Set `UV_PROJECT_ENVIRONMENT` to another folder, for example `~/.venvs/lkml-lineage`, and run `uv sync --all-packages` again.

## Run

```sh
uv run lkml-lineage scan --project <folder of a LookML project>
code --extensionDevelopmentPath="$PWD/packages/vscode" <folder of a LookML project>
```

The extension uses the installed `lkml-lineage`. To use your own version, put the path that `uv run which lkml-lineage` prints (Windows: `uv run where lkml-lineage`) in the setting `lkmlLineage.enginePath`. After a change, run **Developer: Reload Window**.

## Release the extension

In `packages/vscode`, build the file that people install, then attach it to the release:

```sh
npx @vscode/vsce package --no-dependencies
gh release upload <tag> lkml-lineage-<version>.vsix
```

## Checks

CI runs these for every pull request:

```sh
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest
node --test packages/vscode/tests/*.test.js
```

## Where things are

The engine is in `packages/lkml-lineage/src/lkml_lineage/`:

| Module | Does |
|---|---|
| `parser.py`, `cache.py` | Read one LookML or dashboard file, with line numbers, and remember the result |
| `manifest.py`, `deps.py`, `project.py` | Imported projects, and which files each model includes |
| `resolve.py` | `extends` and refinements |
| `fields.py`, `references.py`, `liquid.py` | Which fields exist, and which names the code mentions |
| `graph.py` | Nodes, links and problems |
| `definition.py`, `git.py`, `diff.py`, `versions.py` | Compare two versions |
| `lineage.py`, `changes.py`, `serve.py` | The lineage of one object, the changes as a graph, and the questions of an editor |
| `report.py`, `markdown.py`, `show.py`, `cli.py` | Output and the command line |
| `looker_rules.py` | Every fixed list of Looker keywords, with the page that defines it |

The extension in `packages/vscode/` is plain JavaScript without packages or a build step: `extension.js` follows the cursor and opens code, `engine.js` talks to `lkml-lineage serve`, and `media/` places and draws the boxes and holds the icons.

## The editor protocol

The extension starts `lkml-lineage serve --stdio` once for each window. They exchange JSON-RPC 2.0 messages with the `Content-Length` headers of the [Language Server Protocol](https://microsoft.github.io/language-server-protocol/). Messages for people go to stderr.

| Method | Parameters | Result |
|---|---|---|
| `initialize` | `protocol: 1` | `protocol`, `engine_version`. Another protocol number is an error |
| `graph/at` | `file` (full path), `line` (from 1) | `ids` (one for each model), `message`, `unreadable` (files), `version` |
| `graph/lineage` | `id`, `up`, `down` (`null`: no limit), `open` (ids of views to show all fields of, may be left out) | `focus`, `level`, `nodes`, `arrows`, `explores`, `total`, `version` |
| `graph/changes` | `file`, `base` (branch, or `null`), `model` (id, or `null`) | `base`, `branches`, `message`, `commit`, `changed` (number), `summary`, `model`, `models`, `nodes`, `arrows`, `explores`, `total`, `statuses` (a word for each object of every model), `problems`, `unreadable`, `version` |
| `graph/pullRequest` | `file`, `base` | `text` (Markdown), `uncommitted` (files) |
| `graph/search` | `file`, `text` | `found` (12 at most), `total` |
| `workspace/filesChanged` | | None, it is a notification. The project is read again with the next question |
| `shutdown` | | `null`, and the program ends. It also ends when its input is closed |

- `graph/at` finds the project of the file, like the [commands](docs/usage/commands.md#exit-codes) do. A file of an imported project stays in the project that imports it.
- `hidden` of a node is the number of fields of a view that are not shown.
- A problem with the base, such as a branch that does not exist, is the `message` of `graph/changes` and not an error, so that the user can choose another one. The rest is then left out.
- `version` changes when the project was read again.
- Errors: `-32601` unknown method, `-32602` wrong parameters, `-32603` internal, `1001` the project cannot be loaded. The text is shown to the user. Problems in the LookML are never errors.

## Pull requests

- Examples are made up. Never add LookML, names or SQL from a real project.
- Rules about Looker follow [its documentation](https://docs.cloud.google.com/looker/docs), with the page linked in the [LookML rules](docs/reference/lookml-rules.md).
