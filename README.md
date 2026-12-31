<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/logo-wordmark-dark.svg">
    <img src="docs/images/logo-wordmark-light.svg" alt="lkml-lineage" width="317">
  </picture>
</p>

<p align="center"><b>Open-source lineage for LookML: see what depends on what, and what a change affects</b></p>

<p align="center">
  <a href="docs/README.md">Docs</a> · <a href="#quickstart">Quickstart</a> · <a href="#what-it-looks-like">Example</a> · <a href="#what-it-covers">Coverage</a> · <a href="#how-lkml-lineage-works">How it works</a> · <a href="#faq">FAQ</a>
</p>

<p align="center">
  <img src="docs/images/LookML-Lineage-Demo-0.2.1-v3.gif" alt="Captioned demo in VS Code: the lineage of a field followed through extends, two edits saved without a commit, what is changed, broken and affected, the choice of branch to compare with, a click from a broken join to its code, and lkml-lineage show in the terminal" width="900">
</p>

The extension on a made-up bakery project. Click a picture to see it full size.

<table>
  <tr>
    <td width="50%" valign="top">
      <a href="docs/images/vscode-changes.png"><img src="docs/images/vscode-changes.png" alt="The Changes tab: a modified and a deleted field, the broken join, and the affected measure and dashboard tile"></a>
      <br><br>
      <b><a href="docs/usage/vscode.md#see-what-your-changes-affect">What a change affects</a></b>
      <br>
      What you changed, what broke and what is affected, before you push. Click an object to see how the change gets there.
    </td>
    <td width="50%" valign="top">
      <a href="docs/images/vscode-lineage.png"><img src="docs/images/vscode-lineage.png" alt="The Lineage tab: the tables, views, joins and dashboard around the explore orders"></a>
      <br><br>
      <b><a href="docs/usage/vscode.md#see-the-lineage">Lineage at your cursor</a></b>
      <br>
      What an object uses and what uses it, here for an explore. Click an object to open its code.
    </td>
  </tr>
</table>

## What is lkml-lineage?

lkml-lineage is an **open-source command line tool and VS Code extension that reads a LookML project and builds its lineage graph**.

- Git shows which lines changed, but not what depends on them.
- In LookML, one field can be used by other fields, joins, derived tables and every view that extends its own, often in files that the pull request doesn't show.

lkml-lineage follows those links. It lists what your change affects or breaks, and writes a graph that you can paste into a GitHub pull request.

You get **the text changes from Git** and **the dependencies from lkml-lineage**.

## What it looks like

A project where `customer_facts` is a derived table built from the `orders` explore.

**1. The LookML** in `orders.view.lkml`:

```lookml
view: orders {
  dimension: customer_id {}
  dimension: amount { type: number sql: ${TABLE}.amount ;; }
  dimension: cost { type: number sql: ${TABLE}.cost ;; }
  measure: total_revenue { type: sum sql: ${amount} ;; }
  measure: margin { type: sum sql: ${amount} - ${cost} ;; }
}
```

**2. A branch changes it.** It gives `amount` another column and deletes `cost`:

```diff
-  dimension: amount { type: number sql: ${TABLE}.amount ;; }
-  dimension: cost { type: number sql: ${TABLE}.cost ;; }
+  dimension: amount { type: number sql: ${TABLE}.net_amount ;; }
```

**3. lkml-lineage shows what depends on it**, including a field in a file that the branch didn't touch:

```mermaid
flowchart LR
  subgraph g1["customer_facts"]
    n1["lifetime_value"]
  end
  subgraph g2["orders"]
    n2["amount<br/>modified: sql"]
    n3["cost<br/>deleted"]
    n4["margin<br/>broken"]
    n5["total_revenue"]
  end
  n2 --> n4
  n2 --> n5
  n3 --> n4
  n5 --> n1
  classDef modified fill:#fff3cd,stroke:#b58100,color:#000
  class n2 modified
  classDef deleted fill:#e2e3e5,stroke:#6c757d,color:#000,stroke-dasharray:4
  class n3 deleted
  classDef broken fill:#f8d7da,stroke:#b02a37,color:#000,stroke-width:3px
  class n4 broken
```

## Quickstart

### Fastest start: one prompt

Open your LookML project in Claude Code, Codex or Cursor and paste:

```text
Set up lkml-lineage (https://github.com/Chicong00/lkml-lineage) and give me a first review of my LookML project.

1. Check that `git` and `uv` are installed. If one is missing, tell me how to install it and wait.
2. Run `uv tool install "git+https://github.com/Chicong00/lkml-lineage@v0.2.1#subdirectory=packages/lkml-lineage"`.
3. In this project, run `lkml-lineage scan`.
4. Tell me how many objects and links it found. List the problems with their file and line, errors first, and don't fix them.
5. Don't change any file in this project.
```

### Or step by step

#### 1. Install lkml-lineage

You need [Git](https://git-scm.com/downloads) and [uv](https://docs.astral.sh/uv/getting-started/installation/). Then run:

```sh
uv tool install "git+https://github.com/Chicong00/lkml-lineage@v0.2.1#subdirectory=packages/lkml-lineage"
```

For step-by-step instructions on Windows, macOS and Linux, and for updating and removing, see [Install](docs/usage/install.md).

#### 2. Check your project

In the folder of your LookML project:

```sh
lkml-lineage scan
```

It lists problems that are already in the project, such as links to fields that don't exist, then counts what it found. For example:

```text
orders.view.lkml:5: warning LKML-W001: 'cost' is a broken link: there is no field 'cost' in 'orders'
Nodes: 13 (4 dimension, 2 explore, 2 measure, 1 model, 1 table, 1 unresolved, 2 view)
Links: 13 (2 derives_from, 2 includes, 2 joins, 7 references)
Problems: 1 (1 warning)
```

This step is optional: `diff` reads the project itself.

#### 3. See what your change affects

```sh
lkml-lineage diff --base main
```

For the change in [What it looks like](#what-it-looks-like), it prints:

```text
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

Run it again whenever you want, after saving your files.

#### 4. Add it to a pull request

Commit your changes, then run:

```sh
lkml-lineage diff --base main --format markdown --out lineage.md
```

Paste the content of `lineage.md` into the description of the pull request. See [Pull requests](docs/usage/pull-requests.md).

#### 5. See it in VS Code or Cursor (optional)

Download `lkml-lineage-0.2.1.vsix` from the [release](https://github.com/Chicong00/lkml-lineage/releases/tag/v0.2.1), then run **Extensions: Install from VSIX...** from the Command Palette. See [VS Code](docs/usage/vscode.md).

## Key features

- **Impact of a change**: compare your work with `main` and see every changed, broken and affected object, with the path between them. Saving your files is enough: you don't need to commit or push.
- **Lineage at your cursor**: in [VS Code](docs/usage/vscode.md), see what a model, explore, view, field or dashboard uses and what uses it, also when nothing changed. Without VS Code, `lkml-lineage show orders.amount` lists it.
- **Ready for pull requests**: one command writes a graph and tables as text. Paste it into a pull request, and GitHub shows the graph as a picture.
- **Readable by AI reviewers**: the same text contains every name, file and line, so Copilot and other agents can use it.
- **Lineage as code**: the whole graph is one JSON file with a documented [format](docs/reference/graph.md).

## How lkml-lineage works

```mermaid
flowchart LR
  files["LookML files"] --> read["1. Read"] --> resolve["2. Resolve"] --> link["3. Link"] --> result["Lineage graph"]
  result --> scan["scan: problems, JSON"]
  result --> diff["4. Compare: text, JSON, pull request"]
  old["The same project in Git, before your change"] --> diff
```

1. **Read** every LookML file in your folder. Files that didn't change since the last run come from a cache.
2. **Resolve** each model as Looker does: follow `include`, then apply `extends` and refinements.
3. **Link** each object to what it uses: `${field}`, joins, filters, derived tables, Liquid and more.
4. **Compare** (`diff` only): build the same graph for the commit where your branch started, find the differences, and follow the links from each change to everything that uses it.

## What it covers

| For your LookML project | ✅ It does | ❌ It doesn't |
|---|---|---|
| **LookML** | Read models, explores, joins, views, fields, sets and datagroups, with `extends`, refinements, derived tables and [imported projects](docs/usage/commands.md#imported-projects) | Read views, explores and models in the old YAML format, or link access grants and the fields named in `test` |
| **SQL and Liquid** | Follow `${...}` and Liquid references | Read tables and columns named inside SQL, or run any SQL |
| **Dashboards** | Link LookML dashboards, tile by tile | Include Looks and user-defined dashboards, which are not in the code |
| **Changes** | List what is changed, broken and affected, with the path between them | Say whether a change is right, or how your numbers change |
| **Problems** | Report broken links and files it cannot read | Replace Looker's validators |
| **Your project** | Read the files on your computer and their Git history | Change your files, or need access to Looker or your database |
| **Where you use it** | Command line, VS Code panel, JSON, and text for a pull request | Run inside Looker |

Where Looker's documentation does not say what some code means, lkml-lineage reports it instead of guessing: see the [LookML rules](docs/reference/lookml-rules.md).

## FAQ

<details>
<summary><b>How is this different from the diff in GitHub?</b></summary>

GitHub shows the lines that changed. lkml-lineage shows the objects that use them, also when they are in files the pull request doesn't contain. Use both.
</details>

<details>
<summary><b>How is this different from Looker's own validators?</b></summary>

Looker's validators find errors. lkml-lineage also shows what a working change reaches, and it runs on your computer before you push. It doesn't replace them: it never runs SQL and doesn't know your database.
</details>

<details>
<summary><b>Does my code leave my computer?</b></summary>

No. Only `lkml-lineage deps` uses the network, to download projects that yours imports. A cache on your computer contains your LookML, including SQL: see [Your data](docs/usage/commands.md#your-data).
</details>

<details>
<summary><b>Can Copilot use the result?</b></summary>

The graph and the tables are plain text, so it can read them. Paste them into the pull request description before you ask for a review: see [Copilot code review](docs/usage/pull-requests.md#copilot-code-review).
</details>

## Learn more

- [Documentation](docs/README.md): install, commands, pull requests, problems, LookML rules and the graph format
- [DEVELOPMENT.md](DEVELOPMENT.md): work on lkml-lineage itself
- [SECURITY.md](SECURITY.md): report a security problem
- [Issues](https://github.com/Chicong00/lkml-lineage/issues): questions and problems. They are public, so don't include LookML or names from your company

## License

lkml-lineage is licensed under the [Apache License 2.0](LICENSE). It is an independent project, not affiliated with or endorsed by Google or Looker.
