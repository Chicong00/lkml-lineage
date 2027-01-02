# Commands

Run them in the folder of your LookML project, or add `--project FOLDER`.

## Check a project

```sh
lkml-lineage scan
```

It lists the problems, then counts the objects and links:

```
orders.view.lkml:5: warning LKML-W001: 'cost' is a broken link: there is no field 'cost' in 'orders'
Nodes: 13 (4 dimension, 2 explore, 2 measure, 1 model, 1 table, 1 unresolved, 2 view)
Links: 13 (2 derives_from, 2 includes, 2 joins, 7 references)
Problems: 1 (1 warning)
```

| Code starts with | Meaning |
|---|---|
| `LKML-E` | Error, such as a file that cannot be read |
| `LKML-W` | Warning, such as a link to a field that does not exist |
| `LKML-I` | Information, such as code that Looker's documentation does not explain, or a file that no model includes |

All codes are in the [LookML rules](../reference/lookml-rules.md#problem-codes).

`lkml-lineage scan --out graph.json` also writes the whole [graph](../reference/graph.md) as JSON, for scripts and AI agents. `--out -` writes only the JSON, to standard output. `--strict` makes `scan` fail when there is an error.

## See what your change affects

While you work, run:

```sh
lkml-lineage diff --base main
```

It compares the files on your disk with the commit where your branch left `main`. Saved changes count, also when they aren't committed yet.

```
2 changed, 1 broken link, 2 affected

Changed:
  orders.amount  modified: sql  [orders.view.lkml:3]
  orders.cost  deleted  [orders.view.lkml:4]

Broken links:
  orders.margin > orders.cost  [orders.view.lkml:5]

Affected:
  orders.amount > orders.total_revenue > customer_facts.lifetime_value  [customer_facts.view.lkml:9]
  orders.amount > orders.total_revenue  [orders.view.lkml:4]

Explores: customer_facts, orders
```

| Word | Meaning |
|---|---|
| Changed | Added, modified or deleted. Changes to only a label, a description or a format are not listed |
| Broken links | An object that uses something that no longer exists |
| Affected | An object that uses something changed. The line shows the path from the change |
| `conditional` | Affected only through Liquid, or through a join that only some queries use |
| Explores | Explores that contain any of these. A field that an explore leaves out with `fields:` does not count |
| Dashboards | Dashboards that contain any of these |

Your files and branches are never changed. If your branch started from another branch, use its name instead of `main`.

| Option | What it does |
|---|---|
| `--head REF` | Compares a branch or commit instead of the files on your disk |
| `--format text\|json\|markdown` | `markdown` is for a [pull request](pull-requests.md) and compares commits only |
| `--out FILE` | Writes the result to a file |
| `--depth N` | Follows at most N links from a change |
| `--fail-on broken\|impacted\|changed` | Exits with code 1, for [CI](#exit-codes). `broken`: broken links. `impacted`: also affected objects. `changed`: any change. The default, `none`, never fails |

To add the result to a pull request, see [pull requests](pull-requests.md).

## How changes are worked out

- Both versions are read in full and compared. An object is **modified** when its links change, or a parameter that decides its value, such as `sql`, `type`, the `filters` of a measure or the `relationship` of a join. Moving a file, or editing only spaces and comments in SQL, is not a change.
- A change is passed on to everything that uses the object. It stops where a view that `extends` another one overrides the changed parameter, unless it uses `${EXTENDED}`.
- A link that is only used for display, drilling or caching, such as `drill_fields`, does not pass a change on.
- A changed join makes its explore `conditional`, because Looker only uses a join when a query needs it. With `always_join` it is `affected`.
- A dashboard tile is modified when its query changes, and a dashboard filter when its `default_value` changes. How they look is not compared.
- A link that was already broken before your change is not reported again.
- A file that cannot be read is named and the result is marked as incomplete.
- Files that Git ignores do not count. Looks and user-defined dashboards are not included, because they are not in the code.

## See what an object uses

Without a change, ask for one object. This is the [lineage in VS Code](vscode.md) as text:

```sh
lkml-lineage show orders.total_revenue
```

```
measure orders.total_revenue (sum)  [orders.view.lkml:4]

Uses:
  orders.amount  [orders.view.lkml:3]

Used by:
  customer_facts.lifetime_value  [customer_facts.view.lkml:9]
  view customer_facts  [customer_facts.view.lkml:1]

Explores: orders
```

An object below another one is found through it. Use the names that `diff` prints. If a name fits several objects, they are listed: add the kind (`explore orders`) or the model (`--model sales`).

`--depth 1` shows only direct links. `--format json` writes the same for scripts.

**AI agents:** to let Copilot, Claude Code or Cursor use it, add this to the instructions of your LookML project, such as `AGENTS.md`:

```text
Before you change or review LookML, run `lkml-lineage show <view>.<field>` to see what uses it.
After a change, run `lkml-lineage diff --base main` to see what it breaks and affects.
```

## Imported projects

If your `manifest.lkml` imports other projects, download them once, and again when their version changes:

```sh
lkml-lineage deps
```

Run it only for a project that you trust: `manifest.lkml` says which servers are contacted with your Git access.

It uses your own Git access and the versions in `manifest_lock.lkml`. A `local_dependency` has no address in the manifest, so give its folder:

```sh
lkml-lineage deps --local shared_project=../shared_project
```

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Success |
| 1 | `diff --fail-on` found what it was asked to fail on |
| 2 | Wrong options, or a `show` name that fits no object or several |
| 3 | The project cannot be read: no LookML files, or a branch that Git does not know |
| 4 | `scan --strict` found errors. Warnings alone never fail |

`--project FOLDER` (or `-p`) works with every command that reads a project. Without it, the project is the nearest folder above you with a `manifest.lkml`, else the Git repository, else the current folder. Results go to standard output, and messages to standard error.

## LookML you did not write

Names and paths come from the project, so lkml-lineage treats them as untrusted:

- Control characters, including marks that change the direction of text, are shown as escapes such as `\x1b` in text and Markdown. JSON has them as they are.
- A file that is a link to somewhere outside its project is not read, and gets `LKML-E001`.
- `diff` refuses a commit with a `\` in the path of a LookML file.
- Git is run without `core.fsmonitor`, which a repository's configuration can set to any program.

## Your data

- Nothing is sent anywhere. Only `lkml-lineage deps` uses the network, to download the projects you import.
- The cache makes the next run faster. **It contains your LookML, including SQL**, and downloaded projects:

  | System | Folder |
  |---|---|
  | Windows | `%LOCALAPPDATA%\lkml-lineage\cache` |
  | Mac, Linux | `~/.cache/lkml-lineage` |

- `LKML_LINEAGE_CACHE_DIR` moves the cache to another folder.
- You can delete the folder at any time. Afterwards, run `deps` again if you import projects.
- `--no-cache` runs `scan`, `diff` or `show` without reading or writing it.
- `lineage.md` contains names, files and lines, but no SQL.
