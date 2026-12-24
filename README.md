# lkml-graph

See what depends on what in a LookML project, and what a change affects.

> **Status: early version.** The commands below work. The VS Code extension is not built yet. The tool has not been tried on Windows or on a large real project, so please [report](https://github.com/Chicong00/LookML-Lineage-CLI/issues) what goes wrong.

## Example

A branch changes the SQL of `orders.amount` and deletes `orders.cost`. Git shows two changed lines. `lkml-graph diff` shows what depends on them:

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

You can paste this graph, with links to the code, into a GitHub pull request.

## Quick start

You need [Git](https://git-scm.com/downloads) and [uv](https://docs.astral.sh/uv/getting-started/installation/).

```
uv tool install "git+https://github.com/Chicong00/LookML-Lineage-CLI#subdirectory=packages/lkml-graph"
```

Then, in the folder of your LookML project:

```
lkml-graph scan
lkml-graph diff --base main
lkml-graph diff --base main --format markdown --out lineage.md
```

1. `scan` lists the problems in the project, such as broken links.
2. `diff` lists what your changes affect.
3. The last command writes the text for a pull request.

The [guide](docs/guide.md) explains each step.

## How it works

```mermaid
flowchart LR
  files["LookML files"] --> read["1. Read"] --> resolve["2. Resolve"] --> link["3. Link"] --> result["Lineage graph"]
  result --> scan["scan: problems, JSON"]
  result --> diff["4. Compare: text, JSON, pull request"]
  old["The same project in Git, before your change"] --> diff
```

1. **Read** every LookML file in your folder. Files that did not change since the last run come from a cache.
2. **Resolve** each model as Looker does: follow `include`, then apply `extends` and refinements.
3. **Link** each object to what it uses: `${field}`, joins, filters, derived tables, Liquid and more. The result is a graph.
4. **Compare** (`diff` only): build the same graph for the commit where your branch started, find the differences, and follow the links from each change to everything that uses it.

The rules come from Looker's documentation. Where it does not say what some code means, the tool reports that instead of guessing.

## What it covers

| Works now | Planned | Not included |
|---|---|---|
| Models, explores, joins, views, fields, sets | LookML dashboards | Looks and user-defined dashboards |
| `extends` and refinements | VS Code extension with a live graph | Tables and columns named inside SQL |
| Derived tables, datagroups | Explores drawn as an ERD | |
| Liquid | | |

## Your data

The tool reads files on your computer. It needs no access to Looker and no API key. Only `lkml-graph deps`, which downloads imported projects, uses the network. The cache on your computer contains your LookML, including SQL: see [Your data](docs/guide.md#your-data).

## More

- [Guide](docs/guide.md): install, commands, pull requests, problems.
- [Demo](docs/demo/index.html) of the planned VS Code extension: clone the repo and open the file in a browser.
- Design: [graph format](docs/specs/01-graph-schema.md), [LookML rules](docs/specs/02-lookml-edge-cases.md), [commands](docs/specs/03-cli-and-bridge-contract.md), [diff](docs/specs/04-impact-diff.md).

## License

[Apache-2.0](LICENSE). This is an independent project, not affiliated with or endorsed by Google or Looker.
