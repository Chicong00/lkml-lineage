# Troubleshooting

| Message | What to do |
|---|---|
| `No LookML files found` | Go to the project folder, or add `--project FOLDER` |
| `is not in a git repository` | `diff` needs Git. `scan` does not |
| `'main' is not a branch, tag or commit` | Use the name of your main branch, or `origin/main` if you do not have it locally |
| `The two versions have no common commit` | Your clone may be incomplete: run `git fetch --unshallow` |
| `Imported projects are missing` | Run `lkml-lineage deps`: see [imported projects](commands.md#imported-projects) |
| `INCOMPLETE: ... cannot be read` | Run `lkml-lineage scan` to see the line with the error, and fix it |
| `has changes that are not committed` | Commit them if they belong in the pull request. Otherwise ignore the warning |

In VS Code:

| Message | What to do |
|---|---|
| `The program lkml-lineage was not found` | [Install it](install.md), then click **Restart**. If it is installed, put its full path in the setting `lkmlLineage.enginePath` |
| `This version of lkml-lineage is too old` | [Install the newest release](install.md#update), then click **Restart** |
| `lkml-lineage stopped` | The message ends with the reason. Click **Restart**. All messages are in the **Output** panel, under **LookML Lineage** |
| `No model includes this file` | Looker does not use the file either, until a model includes it |
| `Cannot be read, so changes in it are missing here` | Fix the file: `lkml-lineage scan` shows the line with the error |

For anything else, open an [issue](https://github.com/Chicong00/lkml-lineage/issues). Issues are public, so **do not include LookML, SQL or names from your company**. The command, the problem code and a small made-up example are enough.
