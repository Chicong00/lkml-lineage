# Pull requests

Add the lineage of a change to its GitHub pull request, so reviewers see what depends on it.

## Add the lineage

1. Commit your changes. This format only compares commits.
2. Write the text:
   ```sh
   lkml-lineage diff --base main --format markdown --out lineage.md
   ```
3. Open `lineage.md`, copy everything, and paste it into the **description** of the pull request. GitHub draws the graph.
4. After new commits, run it again and replace the text. The first line names the commits it describes.

Do not commit `lineage.md`. The links to the code work after your branch is pushed.

## Copilot code review

Copilot can read the graph and the tables as text. GitHub names [pull request descriptions](https://docs.github.com/en/copilot/concepts/agents/code-review) as a source of context, so paste the text there before you ask for a review. To tell Copilot what the text is, add this to `.github/copilot-instructions.md` in your LookML repository:

```markdown
The "LookML lineage" section of a pull request description lists what depends on the changed fields.
Use it to check affected files that are not part of the diff.
```
