# Troubleshooting

| Message | What to do |
|---|---|
| `No LookML files found` | Go to the project folder, or add `--project FOLDER` |
| `is not in a git repository` | `diff` needs Git. `scan` does not |
| `'main' is not a branch, tag or commit` | Use the name of your main branch, or `origin/main` if you do not have it locally |
| `The two versions have no common commit` | Your clone may be incomplete: run `git fetch --unshallow` |
| `Imported projects are missing` | Run `lkml-graph deps`: see [imported projects](commands.md#imported-projects) |
| `INCOMPLETE: ... cannot be read` | Run `lkml-graph scan` to see the line with the error, and fix it |
| `has changes that are not committed` | Commit them, or leave them out on purpose |

For anything else, open an [issue](https://github.com/Chicong00/LookML-Lineage-CLI/issues). Issues are public, so **do not include LookML, SQL or names from your company**. The command, the problem code and a small made-up example are enough.
