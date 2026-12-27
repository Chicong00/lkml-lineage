<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/logo-wordmark-dark.svg">
    <img src="docs/images/logo-wordmark-light.svg" alt="lkml-graph" width="280">
  </picture>
</p>

<p align="center"><b>Open-source lineage for LookML: see what depends on what, and what a change affects</b></p>

<p align="center">
  <a href="docs/usage/README.md">Docs</a> · <a href="#quickstart">Quickstart</a> · <a href="#how-lkml-graph-works">How it works</a> · <a href="#faq">FAQ</a>
</p>

<!-- Demo: add an image or video here, with a one-line caption. -->

> **Early version.** The commands below work. The [VS Code extension](docs/usage/vscode.md) shows the lineage at your cursor, but is not in the Marketplace yet. The tool has not been tried on Windows or on a large real project.

## What is lkml-graph?

lkml-graph is an **open-source command line tool and VS Code extension that reads a LookML project and builds its lineage graph**.

- Git shows which lines changed, but not what depends on them.
- In LookML, one field can be used by other fields, joins, derived tables and every view that extends its own, often in files that the pull request doesn't show.

lkml-graph follows those links. It lists what your change affects or breaks, and writes a graph that you can paste into a GitHub pull request.

You get **the text changes from Git** and **the dependencies from lkml-graph**.

## Key features

- **Impact of a change**: compare your work with `main` and see every changed, broken and affected object, with the path between them. Saving your files is enough: you don't need to commit or push.
- **Lineage at your cursor**: in [VS Code](docs/usage/vscode.md), see what a model, explore, view, field or dashboard uses and what uses it, also when nothing changed. Without VS Code, `lkml-graph show orders.amount` lists it.
- **Ready for pull requests**: one command writes a graph and tables as text. Paste it into a pull request, and GitHub shows the graph as a picture.
- **Readable by AI reviewers**: the same text contains every name, file and line, so Copilot and other agents can use it.
- **Lineage as code**: the whole graph is one JSON file with a documented [format](docs/designs/graph.md).
- **No guessing**: the rules come from Looker's documentation. Where it doesn't say what some code means, the tool reports that.
- **Local**: it reads files on your computer. No Looker access, no API key.

## Quickstart

### Fastest start: one prompt

Open your LookML project in Claude Code, Codex or Cursor and paste:

```text
Set up lkml-graph (https://github.com/Chicong00/LookML-Lineage-CLI) and show me what my LookML changes affect.

1. Check that `git` and `uv` are installed. If one is missing, tell me how to install it and wait.
2. Run `uv tool install "git+https://github.com/Chicong00/LookML-Lineage-CLI#subdirectory=packages/lkml-graph"`.
3. In this project, run `lkml-graph scan` and summarize the problems that are already there.
4. Run `lkml-graph diff --base main` (use my main branch if it has another name) and show me what is changed, broken and affected.
5. Don't change any LookML.
```

### Or step by step

#### 1. Install lkml-graph

You need [Git](https://git-scm.com/downloads) and [uv](https://docs.astral.sh/uv/getting-started/installation/). Then run:

```sh
uv tool install "git+https://github.com/Chicong00/LookML-Lineage-CLI#subdirectory=packages/lkml-graph"
```

See [Install](docs/usage/install.md) for Windows, updating and removing.

#### 2. Check your project

In the folder of your LookML project:

```sh
lkml-graph scan
```

It lists problems that are already in the project, such as links to fields that don't exist. This step is optional: `diff` reads the project itself.

#### 3. See what your change affects

```sh
lkml-graph diff --base main
```

Run it again whenever you want, after saving your files. Install once, and nothing else has to be repeated.

#### 4. Add it to a pull request

Commit your changes, then run:

```sh
lkml-graph diff --base main --format markdown --out lineage.md
```

Paste the content of `lineage.md` into the description of the pull request. See [Pull requests](docs/usage/pull-requests.md).

## How lkml-graph works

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

**3. lkml-graph shows what depends on it**, including a field in a file that the branch didn't touch:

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

## What it covers

|                                                | Now | Planned |
| ---------------------------------------------- | --- | ------- |
| Models, explores, joins, views, fields, sets   | ✅   |         |
| `extends` and refinements                      | ✅   |         |
| Derived tables and datagroups                  | ✅   |         |
| Liquid                                         | ✅   |         |
| LookML dashboards                              | ✅   |         |
| Lineage at the cursor in VS Code               | ✅   |         |
| Changes and what they affect in VS Code        | ✅   |         |
| Explores drawn as an ERD                       | —   | ✅       |
| Tables and columns named inside SQL            | —   | Later   |
| Looks and user-defined dashboards              | —   | —       |

## FAQ

<details>
<summary><b>How is this different from the diff in GitHub?</b></summary>

GitHub shows the lines that changed. lkml-graph shows the objects that use them, also when they are in files the pull request doesn't contain. Use both.
</details>

<details>
<summary><b>How is this different from Looker's own validators?</b></summary>

Looker's validators find errors. lkml-graph also shows what a working change reaches, and it runs on your computer before you push. It doesn't replace them: it never runs SQL and doesn't know your database.
</details>

<details>
<summary><b>Does it need access to Looker?</b></summary>

No. It reads the LookML files in your folder and the history in Git. That is also why Looks and user-defined dashboards are not included: they are stored in Looker, not in the code.
</details>

<details>
<summary><b>Does my code leave my computer?</b></summary>

No. Only `lkml-graph deps` uses the network, to download projects that yours imports. A cache on your computer contains your LookML, including SQL: see [Your data](docs/usage/commands.md#your-data).
</details>

<details>
<summary><b>Can Copilot use the result?</b></summary>

The graph and the tables are plain text, so it can read them. Paste them into the pull request description before you ask for a review: see [Copilot code review](docs/usage/pull-requests.md#copilot-code-review).
</details>

<details>
<summary><b>What does it do when it isn't sure?</b></summary>

It says so. Code that Looker's documentation doesn't explain gets an information message and no link, so the graph doesn't contain guesses.
</details>

<details>
<summary><b>Can it change my project?</b></summary>

No. It never writes to your LookML files, branches or commits. It only writes the output file you name, and its cache.
</details>

## Learn more

- [Usage](docs/usage/README.md): install, commands, pull requests, problems
- [Designs](docs/README.md#designs): the graph, the LookML rules, the diff
- [DEVELOPMENT.md](DEVELOPMENT.md): work on lkml-graph itself
- [Issues](https://github.com/Chicong00/LookML-Lineage-CLI/issues): questions and problems. They are public, so don't include LookML or names from your company

## License

lkml-graph is licensed under the [Apache License 2.0](LICENSE). It is an independent project, not affiliated with or endorsed by Google or Looker.
