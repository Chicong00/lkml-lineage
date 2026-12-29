# lkml-lineage

Open-source lineage for LookML: see what depends on what, and what a change affects.

```sh
uv tool install "git+https://github.com/Chicong00/lkml-lineage@v0.2.1#subdirectory=packages/lkml-lineage"
```

| Command | What it does |
|---|---|
| `lkml-lineage scan` | Lists problems, such as broken links, and writes the lineage graph as JSON |
| `lkml-lineage diff --base main` | Lists what your changes affect, also as text for a pull request |
| `lkml-lineage show orders.amount` | Lists what an object uses and what uses it |
| `lkml-lineage deps` | Downloads the projects that `manifest.lkml` imports |

It reads local files and needs no access to Looker. This is an early version.

[Project](https://github.com/Chicong00/lkml-lineage) · [Docs](https://github.com/Chicong00/lkml-lineage/blob/main/docs/README.md)
