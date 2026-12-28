# lkml-graph

Open-source lineage for LookML: see what depends on what, and what a change affects.

```sh
uv tool install "git+https://github.com/Chicong00/LookML-Lineage-CLI@v0.1.0#subdirectory=packages/lkml-graph"
```

| Command | What it does |
|---|---|
| `lkml-graph scan` | Lists problems, such as broken links, and writes the lineage graph as JSON |
| `lkml-graph diff --base main` | Lists what your changes affect, also as text for a pull request |
| `lkml-graph show orders.amount` | Lists what an object uses and what uses it |
| `lkml-graph deps` | Downloads the projects that `manifest.lkml` imports |

It reads local files and needs no access to Looker. This is an early version.

[Project](https://github.com/Chicong00/LookML-Lineage-CLI) · [Docs](https://github.com/Chicong00/LookML-Lineage-CLI/blob/main/docs/README.md)
