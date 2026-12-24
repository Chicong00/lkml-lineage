# Commands

*`scan`, `diff`, `deps` and the scan cache are built. `select`, `export`, `serve`, `doctor`, the selectors and the bridge protocol are being designed.*

The command line, its exit codes, and how the VS Code extension will talk to the engine. All commands accept `--project <dir>` (default: nearest ancestor containing `manifest.lkml`, else the git repository, else cwd).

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
**`lkml-graph scan [--project DIR] [--out graph.json] [--strict]`**: build the canonical graph ([graph](graph.md)), then list every problem as `file:line: severity code: message` and count nodes and links. `--out -` writes only the JSON to stdout. Files that did not change since the last scan are read from the cache (§7), which never changes the result; `--no-cache` turns it off.

**`lkml-graph deps [--local NAME=PATH]`**: download the projects that `manifest.lkml` imports, at the exact commit recorded in `manifest_lock.lkml`, into the user-level cache ([LookML rules](lookml-rules.md) §2). `--local` records the folder of a `local_dependency`, which has no address in the manifest. This is the only command that uses the network. Any command that needs a missing project stops with exit code 3 and says to run `deps`.

**`lkml-graph select <selector...> [--format json|text|mermaid] [--kinds ...] [--edges references,extends,...] [--no-conditional]`** — print nodes/edges matching the selector (§3). Default text output is a list of node ids.

**`lkml-graph export --format json|mermaid [--select <selector>] [--direction LR|TB] [--collapse view|field]`** — serialized graph or subgraph. Mermaid output is deterministic (sorted nodes/edges, no layout hints).

**`lkml-graph diff --base <ref> --head <ref> [--format json|markdown|text] [--out FILE] [--depth N] [--fail-on none|broken|impacted|changed]`** — Git impact diff (v0.3). `--format markdown` writes a summary with a graph, to paste into a pull request ([diff](diff.md) §5). The base is the merge base of the two refs. `--head` defaults to the working tree (`WORKTREE`), or to `HEAD` with `--format markdown`. Commits are read with `git cat-file` into a temporary folder; the user's working tree, index and branches are never touched. `--fail-on impacted` also fails for broken links, and `changed` for any change.

**`lkml-graph serve [--stdio]`** — long-running engine for editors (§4). Default and only transport in v0.x: stdio.

**`lkml-graph --version`**, **`lkml-graph doctor`** (prints engine/python/lkml versions, project detection, cache path).

## 3. Selector grammar (dbt-inspired)
```
selector   := term (WS term)*            # space = union
            | term ("," term)+           # comma = intersection (within one argument)
term       := [ancestors] node [descendants] | "not" term
ancestors  := (INT)? "+"                 # "+x"  all upstream, "2+x" 2 levels
descendants:= "+" (INT)?                 # "x+"  all downstream, "x+2" 2 levels
node       := kind ":" ref | "tag:" ... (reserved) | "path:" glob | "@" node   # "@" = node + all its ancestors' descendants (reserved)
kind       := model | explore | view | pdt | dimension | dimension_group | measure | parameter | filter | table | dashboard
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

## 4. Bridge protocol (VS Code <-> engine)
Transport: `lkml-graph serve --stdio`. Framing and envelope: **JSON-RPC 2.0 with LSP-style `Content-Length` headers** (UTF-8). Chosen over a custom protocol and over a full language server: simple, debuggable, and a real LSP can be layered later. Engine logs go to stderr only.

Lifecycle: extension spawns the engine once per workspace; `initialize` -> `initialized`; engine keeps the parsed graph in memory and re-parses only files reported changed. Engine exit -> extension restarts with backoff and surfaces a status-bar warning.

### Requests (extension -> engine)
| Method | Params | Result |
|---|---|---|
| `initialize` | `{ protocol: 1, projectRoot, clientVersion }` | `{ protocol: 1, engineVersion, schemaVersion, capabilities }` |
| `graph/scan` | `{}` | `{ stats, diagnostics }` (graph itself fetched on demand) |
| `graph/subgraph` | `{ selector, maxNodes?: 1500, collapse?: "view"\|"field", includeConditional?: true }` | `{ nodes, edges, truncated, totalMatched }` |
| `graph/nodeAt` | `{ file, line, character }` | `{ nodeId \| null, candidates: [nodeId] }` (cursor-aware focus: innermost block containing the position) |
| `graph/location` | `{ nodeId }` | `{ file, startLine, endLine, extraLocations[] }` (jump-to-code from graph click) |
| `graph/impactCount` | `{ file }` | `{ blocks: [{ nodeId, startLine, upstream, downstream }] }` (CodeLens) |
| `graph/diff` | `{ base, head, depth? }` | `{ nodes, edges, changed: [{ nodeId, status }], impacted: [{ nodeId, severity, why: [{ nodeId, edgeKind }] }], broken, notImpacted }` (severity rules: [diff](diff.md)) |
| `graph/diffText` | `{ base }` | `{ markdown, uncommitted: [file] }` (**Copy for pull request**: the same text as `diff --format markdown`) |
| `graph/search` | `{ query, limit?: 12 }` | `{ hits: [{ nodeId, kind, file, line }], total }` (every word must match; name matches rank first) |
| `shutdown` | | `null` |

### Notifications
Extension -> engine: `workspace/filesChanged { files: [{ path, change: "created"|"changed"|"deleted" }] }`, `workspace/unsavedBuffer { path, text }` (reserved; the graph is updated on save).
Engine -> extension: `graph/updated { version, changedNodes: [nodeId], diagnostics }`, `engine/progress { token, message, percent? }`, `engine/log { level, message }`.

### Errors
JSON-RPC error codes: `-32602` invalid params (bad selector), `1001` project not found, `1002` git ref not found, `1003` truncated (informational result, not error), `1099` internal. Parse errors in LookML are **never** protocol errors; they are diagnostics. When a saved file cannot be parsed, the engine keeps the last version it could read and reports the file as outdated, so its fields do not look deleted.

### Contract guarantees
- Node/edge payload shape is exactly [graph](graph.md) (no extra layout fields; the webview computes layout with ELK locally).
- `graph/subgraph` never returns more than `maxNodes`; `truncated: true` with `totalMatched` lets the UI offer "expand".
- Every response includes `graphVersion` (monotonic) so the UI can ignore stale replies.
- Protocol version mismatch -> `initialize` fails with a clear message (no silent degradation).

## 5. Bundling note
Extension resolves the engine in order: `lkmlGraph.enginePath` setting -> bundled platform binary -> `lkml-graph` on PATH. `doctor` is exposed in the command palette.

## 6. Design notes
1. The cache is user-level and never inside the repo.
2. `diff` defaults to `--fail-on none`; CI opts in. `--fail-on broken` is the recommended CI setting.
3. The graph for a base ref is cached by commit SHA, so a diff only rebuilds the head side.
4. Box positions a user drags are UI state: kept per view in the editor, cleared by "Reset layout", never written to the repo or the graph JSON.

## 7. Scan cache
- One JSON file for each scanned project, in the folder `parsed` of the user-level cache. `LKML_GRAPH_CACHE_DIR` moves the whole cache.
- It holds the parsed content of each file under the SHA-256 of its bytes. File times are never used, so a changed file is always read again. Files with a parse error are not stored.
- The graph itself is always built from scratch, because one changed file can affect any view.
- It is ignored and written again when it is damaged (checksum) or was written by another version of the parser.
- It is not pickle, because loading a changed pickle file can run code.
- **It contains the LookML of the project, including SQL**, readable only by the user (on Windows, with the permissions of the user's folder). Deleting the folder is always safe: it only makes the next scan slower.
- If it cannot be written, the scan still succeeds and says so on stderr.
