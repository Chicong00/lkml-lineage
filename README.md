# lkml-graph

Lineage, ERDs and impact analysis for LookML, from your terminal and VS Code.

> **Status: design stage.** The specs and an interactive demo exist. The tool itself is not built yet, so there is nothing to install.

## What it will do

- **Explore lineage:** see what a view, field or explore depends on and what depends on it, with dbt-style selectors such as `2+measure:orders.total_revenue+1`.
- **Show joins:** draw an explore as an ERD with relationships and join keys.
- **Review changes:** compare two git refs and list what breaks, what changes value and which LookML dashboards are affected.
- **Run in CI:** post the impact summary on a pull request, and optionally fail the build on broken references.

It reads LookML files directly, so it needs no Looker API access.

## Try the demo

Clone the repo and open [docs/demo/index.html](docs/demo/index.html) in a browser. It simulates the planned VS Code extension and CLI on a small made-up project.

## Design

| Spec | Covers |
|---|---|
| [01: Graph schema](docs/specs/01-graph-schema.md) | Nodes, edges, IDs and the JSON format ([JSON Schema](packages/lkml-graph/src/lkml_graph/graph.schema.json)) |
| [02: LookML edge cases](docs/specs/02-lookml-edge-cases.md) | `extends`, refinements, derived tables, Liquid, missing references |
| [03: CLI and bridge contract](docs/specs/03-cli-and-bridge-contract.md) | Commands, exit codes, selectors, editor protocol |
| [04: Git impact diff](docs/specs/04-impact-diff.md) | Impact rules and severity levels |

The specs describe the planned design and are open to feedback.

## License

[Apache-2.0](LICENSE). This is an independent project, not affiliated with or endorsed by Google or Looker.
