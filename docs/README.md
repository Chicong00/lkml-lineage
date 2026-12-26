# docs

How to use lkml-graph, and how it is designed.

## Usage

For people who work with LookML.

| Guide | For |
|---|---|
| [install](usage/install.md) | Installing, updating and removing lkml-graph. |
| [commands](usage/commands.md) | Checking a project, seeing what a change affects, imported projects, and where your data is stored. |
| [VS Code](usage/vscode.md) | Seeing the lineage of the object at your cursor. |
| [pull requests](usage/pull-requests.md) | Adding the lineage to a GitHub pull request, and using it with Copilot. |
| [troubleshooting](usage/troubleshooting.md) | What common messages mean and what to do. |

## Designs

Why lkml-graph works the way it does: read these before changing the parts they cover.

| Doc | Covers |
|---|---|
| [graph](designs/graph.md) | Nodes, links, ids and the JSON format. Start here. |
| [LookML rules](designs/lookml-rules.md) | How `include`, `extends`, refinements, derived tables, references and Liquid are read, with the Looker page for each rule. All problem codes. |
| [diff](designs/diff.md) | What counts as a change, how it travels along the links, and the pull request text. |
| [commands](designs/commands.md) | The command line, exit codes and the cache. |
| [lineage](designs/lineage.md) | What the VS Code extension shows for the object at the cursor, and how it talks to lkml-graph. |

The [demo](demo/index.html) shows the plan for the VS Code extension on a made-up project. Clone the repo and open the file in a browser.
