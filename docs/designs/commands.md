# Commands

*`scan`, `diff`, `show`, `deps`, `serve` and the scan cache are built. `select`, `export`, `doctor` and the selectors are being designed.*

The command line and its exit codes. All commands accept `--project <dir>` (default: nearest ancestor containing `manifest.lkml`, else the git repository, else cwd).

## 1. Global flags and exit codes
| Flag | Meaning |
|---|---|
| `--project, -p <dir>` | Project root |
| `--no-cache` | Ignore the on-disk cache (user-level: `%LOCALAPPDATA%\lkml-graph\cache` or `~/.cache/lkml-graph`) |
| `--format <json\|text>` | Output format (command-specific defaults) |
| `--quiet / --verbose` | Log level to stderr; **stdout is data only** |
| `--strict` | Treat warnings as errors |

| Exit | Meaning |
|---|---|
| 0 | Success (diff: no impact above threshold) |
| 1 | Diff found changes at/above `--fail-on` level |
| 2 | Usage error (bad flags, bad selector) |
| 3 | Project error (no LookML found, git ref not found) |
| 4 | Parse/resolve **errors** present and `--strict` set (warnings alone never fail) |
| 70 | Internal error (bug); stack trace on stderr |

## 2. Commands
**`lkml-graph scan [--project DIR] [--out graph.json] [--strict]`**: build the canonical graph ([graph](graph.md)), then list every problem as `file:line: severity code: message` and count nodes and links. `--out -` writes only the JSON to stdout. Files that did not change since the last scan are read from the cache (§5), which never changes the result; `--no-cache` turns it off.

**`lkml-graph deps [--local NAME=PATH]`**: download the projects that `manifest.lkml` imports, at the exact commit recorded in `manifest_lock.lkml`, into the user-level cache ([LookML rules](lookml-rules.md) §2). `--local` records the folder of a `local_dependency`, which has no address in the manifest. When the project's own manifest or lock file cannot be read, for example because it links to outside the project, `deps` warns which one and why. This is the only command that uses the network. Any command that needs a missing project stops with exit code 3 and says to run `deps`.

**`lkml-graph select <selector...> [--format json|text|mermaid] [--kinds ...] [--edges references,extends,...] [--no-conditional]`** — print nodes/edges matching the selector (§3). Default text output is a list of node ids.

**`lkml-graph export --format json|mermaid [--select <selector>] [--direction LR|TB] [--collapse view|field]`** — serialized graph or subgraph. Mermaid output is deterministic (sorted nodes/edges, no layout hints).

**`lkml-graph diff --base <ref> --head <ref> [--format json|markdown|text] [--out FILE] [--depth N] [--fail-on none|broken|impacted|changed]`** — Git impact diff (v0.3). `--format markdown` writes a summary with a graph, to paste into a pull request ([diff](diff.md) §5). The base is the merge base of the two refs. `--head` defaults to the working tree (`WORKTREE`), or to `HEAD` with `--format markdown`. Commits are read with `git cat-file` into a temporary folder; the user's working tree, index and branches are never touched. `--fail-on impacted` also fails for broken links, and `changed` for any change.

**`lkml-graph show NAME [--model MODEL] [--depth N] [--format text|json]`**: what one object uses and what uses it, by the rules of the [lineage](lineage.md) §2. For people without VS Code, and for AI agents.
- `NAME` is a name as `diff` prints it (`orders.amount`, `explore orders`, `tile sales.top_brands`), or an [id](graph.md#5-deterministic-ids). The kind can be left out when only one object fits.
- When several objects fit, for example in two models, or none, nothing is chosen: they, or similar names, are listed, and the exit code is 2.
- Every link is followed, unless `--depth` limits it. The text lists each object once, below the one it was found through, with its place in the code. A link that is not a plain reference is named. At most 200 objects are listed, the nearest first, and it says how many there are.
- `--format json` has all objects, each with the one it was found `through`, and all links between them.

**`lkml-graph serve --stdio`**: answer the questions of an editor until its input is closed ([lineage](lineage.md) §4). The VS Code extension starts it by itself.

**`lkml-graph --version`**, **`lkml-graph doctor`** (prints engine/python/lkml versions, project detection, cache path).

## 3. Selector grammar (dbt-inspired)
```
selector   := term (WS term)*            # space = union
            | term ("," term)+           # comma = intersection (within one argument)
term       := [ancestors] node [descendants] | "not" term
ancestors  := (INT)? "+"                 # "+x"  all upstream, "2+x" 2 levels
descendants:= "+" (INT)?                 # "x+"  all downstream, "x+2" 2 levels
node       := kind ":" ref | "tag:" ... (reserved) | "path:" glob | "@" node   # "@" = node + all its ancestors' descendants (reserved)
kind       := model | explore | view | pdt | dimension | dimension_group | measure | parameter | filter | table | dashboard | tile | dashboard_filter
ref        := ident ("." ident)*         # see below
```
Examples:
| Selector | Meaning |
|---|---|
| `view:orders` | view `orders` in every model that has one |
| `view:sales:orders` | view `orders` in model `sales` (model-qualified) |
| `+view:orders` | view + all upstream (what orders depends on) |
| `view:dim_customer+` | view + all downstream |
| `2+measure:orders.total_revenue+1` | 2 levels up, 1 level down |
| `explore:sales:orders` | explore `orders` in model `sales` (model-qualified) |
| `explore:orders` | all explores named orders in any model (warn if >1) |
| `dimension:orders.id` | field `id` of view `orders` |
| `view:orders,not pdt:*` | intersection with negation |
| `path:views/finance/**` | all nodes defined in files under path |
Rules: `*` glob allowed in `ref`; ambiguous selectors return all matches plus a warning; unknown kind -> exit 2; selector that matches nothing -> exit 0 with a stderr warning (exit 2 with `--strict`). "Upstream" = nodes reachable by following edges source->target (dependency direction, [graph](graph.md)). Traversal edge kinds default to all; `--no-conditional` drops `conditional_ref`.

## 4. Design notes
1. The cache is user-level and never inside the repo.
2. `diff` defaults to `--fail-on none`; CI opts in. `--fail-on broken` is the recommended CI setting.
3. The graph for a base ref is cached by commit SHA, so a diff only rebuilds the head side.
4. Names and paths come from the project, so text for people and Markdown show control characters as escapes, such as `\x1b`. That includes marks that change the direction of text. A name cannot move the cursor, or add a line to a result, a warning or an error: each warning and error is one line, also what git reports, and only the list of names for an unclear `show` has several. JSON has them as they are.
5. Git is run without `core.fsmonitor`, which a repository's config can set to any program. Other settings of that config, such as filters, still apply, as they do for `git status`. On Windows, git is taken from the `PATH`, never from the current folder.

## 5. Scan cache
- One JSON file for each scanned project, in the folder `parsed` of the user-level cache. `LKML_GRAPH_CACHE_DIR` moves the whole cache.
- It holds the parsed content of each file under the SHA-256 of its bytes. File times are never used, so a changed file is always read again. Files with a parse error are not stored.
- The graph itself is always built from scratch, because one changed file can affect any view.
- It is ignored and written again when it is damaged (checksum) or was written by another version of the parser.
- It is not pickle, because loading a changed pickle file can run code.
- **It contains the LookML of the project, including SQL**, readable only by the user (on Windows, with the permissions of the user's folder). Deleting the folder is always safe: it only makes the next scan slower.
- If it cannot be written, the scan still succeeds and says so on stderr.
