# Commands

Run them in the folder of your LookML project, or add `--project FOLDER`.

## Check a project

```sh
lkml-graph scan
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

All codes are in the [LookML rules](../designs/lookml-rules.md#0-global-rule-never-crash).

`lkml-graph scan --out graph.json` also writes the whole [graph](../designs/graph.md) as JSON, for scripts and AI agents.

## See what your change affects

While you work, run:

```sh
lkml-graph diff --base main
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
| Explores | Explores that contain any of these |
| Dashboards | Dashboards that contain any of these |

Your files and branches are never changed. If your branch started from another branch, use its name instead of `main`.

To add the result to a pull request, see [pull requests](pull-requests.md).

## See what an object uses

Without a change, ask for one object. This is the [lineage in VS Code](vscode.md) as text:

```sh
lkml-graph show orders.total_revenue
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
Before you change or review LookML, run `lkml-graph show <view>.<field>` to see what uses it.
After a change, run `lkml-graph diff --base main` to see what it breaks and affects.
```

## Imported projects

If your `manifest.lkml` imports other projects, download them once, and again when their version changes:

```sh
lkml-graph deps
```

Run it only for a project that you trust: `manifest.lkml` says which servers are contacted with your Git access.

It uses your own Git access and the versions in `manifest_lock.lkml`. A `local_dependency` has no address in the manifest, so give its folder:

```sh
lkml-graph deps --local shared_project=../shared_project
```

## Your data

- Nothing is sent anywhere. Only `lkml-graph deps` uses the network, to download the projects you import.
- The cache makes the next run faster. **It contains your LookML, including SQL**, and downloaded projects:

  | System | Folder |
  |---|---|
  | Windows | `%LOCALAPPDATA%\lkml-graph\cache` |
  | Mac, Linux | `~/.cache/lkml-graph` |

- You can delete the folder at any time. Afterwards, run `deps` again if you import projects.
- `--no-cache` runs `scan`, `diff` or `show` without reading or writing it.
- `lineage.md` contains names, files and lines, but no SQL.
