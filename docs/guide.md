# Guide

- [Install](#install)
- [Check a project](#check-a-project)
- [See what your change affects](#see-what-your-change-affects)
- [Add it to a pull request](#add-it-to-a-pull-request)
- [Use it with Copilot code review](#use-it-with-copilot-code-review)
- [Imported projects](#imported-projects)
- [If something goes wrong](#if-something-goes-wrong)
- [Your data](#your-data)

## Install

You need [Git](https://git-scm.com/downloads) and [uv](https://docs.astral.sh/uv/getting-started/installation/), which installs Python tools.

1. Install uv, then open a new terminal.

   Windows (not tried yet):
   ```
   winget install --id=astral-sh.uv -e
   ```
   Mac:
   ```
   brew install uv
   ```
2. Install lkml-graph. The command downloads it from GitHub:
   ```
   uv tool install "git+https://github.com/Chicong00/LookML-Lineage-CLI#subdirectory=packages/lkml-graph"
   ```
3. Check that it works:
   ```
   lkml-graph --version
   ```
   If the command is not found, run `uv tool update-shell` and open a new terminal.

| To | Run |
|---|---|
| Update | `uv tool upgrade lkml-graph` |
| Remove | `uv tool uninstall lkml-graph` |

## Check a project

Go to the folder of your LookML project and run:

```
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

All codes are in the [LookML rules](specs/02-lookml-edge-cases.md#0-global-rule-never-crash).

`lkml-graph scan --out graph.json` also writes the whole graph as JSON, for scripts and AI agents.

## See what your change affects

While you work, run this in the project folder. It compares the files on your disk, saved but not yet committed ones included, with the commit where your branch left `main`:

```
lkml-graph diff --base main
```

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

Your files and branches are never changed. If your branch started from another branch, use its name instead of `main`.

## Add it to a pull request

1. Commit your changes. This format only compares commits.
2. Write the text:
   ```
   lkml-graph diff --base main --format markdown --out lineage.md
   ```
3. Open `lineage.md`, copy everything, and paste it into the **description** of the pull request. GitHub draws the graph.
4. After new commits, run it again and replace the text. The first line names the commits it describes.

Do not commit `lineage.md`. The links to the code work after your branch is pushed.

## Use it with Copilot code review

Copilot can read the graph and the tables as text. GitHub names [pull request descriptions](https://docs.github.com/en/copilot/concepts/agents/code-review) as a source of context, so paste the text there before you ask for a review. To tell Copilot what the text is, add this to `.github/copilot-instructions.md` in your LookML repository:

```
The "LookML lineage" section of a pull request description lists what depends on the changed fields.
Use it to check affected files that are not part of the diff.
```

## Imported projects

If your `manifest.lkml` imports other projects, download them once, and again when their version changes:

```
lkml-graph deps
```

It uses your own Git access and the versions in `manifest_lock.lkml`. A `local_dependency` has no address in the manifest, so give its folder:

```
lkml-graph deps --local shared_project=../shared_project
```

## If something goes wrong

| Message | What to do |
|---|---|
| `No LookML files found` | Go to the project folder, or add `--project FOLDER` |
| `is not in a git repository` | `diff` needs Git. `scan` does not |
| `'main' is not a branch, tag or commit` | Use the name of your main branch, or `origin/main` if you do not have it locally |
| `The two versions have no common commit` | Your clone may be incomplete: run `git fetch --unshallow` |
| `Imported projects are missing` | Run `lkml-graph deps` |
| `INCOMPLETE: ... cannot be read` | Run `lkml-graph scan` to see the line with the error, and fix it |
| `has changes that are not committed` | Commit them, or leave them out on purpose |

For anything else, open an [issue](https://github.com/Chicong00/LookML-Lineage-CLI/issues). Issues are public, so **do not include LookML, SQL or names from your company**. The command, the problem code and a small made-up example are enough.

## Your data

- Nothing is sent anywhere. Only `lkml-graph deps` uses the network, to download the projects you import.
- The cache makes the next run faster. **It contains your LookML, including SQL**, and downloaded projects:

  | System | Folder |
  |---|---|
  | Windows | `%LOCALAPPDATA%\lkml-graph\cache` |
  | Mac, Linux | `~/.cache/lkml-graph` |

- You can delete the folder at any time. Afterwards, run `deps` again if you import projects.
- `--no-cache` runs `scan` or `diff` without reading or writing it.
- `lineage.md` contains names, files and lines, but no SQL.
