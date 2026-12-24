# 04: Git Impact Diff

Status: **Draft.** Ships in v0.3. The [demo](../demo/index.html) implements these rules on a sample project, except where noted.

## 1. Definitions
The diff answers one question: **what depends on this change?** Git already shows which text changed, so the diff does not repeat it.

- **added**, **deleted**: the node exists on one side only. Removing `week` from `timeframes` deletes the field `created_week`.
- **modified**: on the *resolved* graph (not text), one of these changed:
  - its links, including a field newly named in `html` or `link`;
  - what decides its value: the `sql*` parameters, `type`, the `filters` of a measure, and the `relationship` of a join.
- **impacted**: an unchanged node downstream of a changed one, within `--depth` (default unlimited).

A change to only a label, a description, or the text of `html` or `link` is not `modified`: nothing depends on it.

Both sides are resolved into full graphs and the graphs are compared. File moves with no semantic change produce an empty diff. The diff never modifies the working tree or index.

**What is compared:**
- The base is the commit where the branch left `--base` (the merge base), as in GitHub's pull request view. Newer commits on `main` therefore never look like changes of the branch.
- While coding, the head is the files on disk. The pull request text compares commits only: its head defaults to `HEAD`, and a warning lists LookML files with uncommitted changes.
- A file that cannot be parsed is reported as unreadable. Its nodes are never reported as deleted, and the summary says that the result is incomplete.

**Not covered:** Looks and user-defined dashboards, because they are not in the code.

## 2. Impact rules
- Impact flows from dependency to dependents over all edges, **except**: a field-level `extends` edge whose child *overrides* the changed parameter (e.g. child redefines `sql`) cuts the chain. An override that uses `${EXTENDED}` does **not** cut it, because the child still contains the parent's definition. Additive parameters (`link`, `filters`, ...) never cut it either. Cutting is decided per parameter, not per field.
- `extends` propagates only from nodes whose **own definition changed**. A child's inherited copy of an unchanged definition is not "changed" just because its parent was impacted; it is impacted only through its own resolved references.
- A new field on a parent appears on every child as an inherited copy: report it once as `added` on the parent, and as `impacted` (not `added`) on children.
- A containing view is `touched` (contains changes), never `modified`, when only its fields changed.
- Deleted node still referenced -> `broken reference`, reported separately from impact.
- A changed view header (e.g. `sql_table_name`, `derived_table`) changes the value of every field in that view. **Not in the demo yet**; needs its own fixture.
- Whitespace and SQL comment edits are normalized before hashing and are not `modified`. **Not in the engine yet:** `sql_hash` still includes comments, and `filters` are not compared.

## 3. Severity
The strongest severity wins.

| Severity | Meaning | Rule |
|---|---|---|
| `broken` | Errors when queried | Hard reference to a deleted or missing node, and everything hard-dependent on it |
| `value` | Same field, different numbers | Reached from a modified node over hard edges |
| `may` | Only under a Liquid condition | Path includes a `conditional_ref` |
| `exposure` | Contains or inherits an affected field; own numbers unchanged | Containing views, explores that join them, inherited copies of new fields |

Every impacted node carries `why`: the shortest path from a changed node.

## 4. Presentation
- Summary first: broken count and affected dashboards, then the graph.
- Only changed and impacted nodes are drawn, with only the affected fields inside each view. Unchanged neighbors are optional.
- `exposure` is hidden by default.
- Selecting a node shows its why-path. Selecting an arrow shows its two ends and whether the change travels through it.
- Impact can be grouped by dashboard or explore.

## 5. Pull request text
A reviewer sees which lines changed, but not what depends on them. `diff --format markdown` writes a text that the author pastes into the description or a comment of a GitHub pull request. GitHub draws [Mermaid](https://docs.github.com/en/get-started/writing-on-github/working-with-advanced-formatting/creating-diagrams) code blocks in pull requests, so the graph needs no image, link or extension.

```
lkml-graph diff --base main --format markdown --out impact.md
```

The parts, in this order. A part with nothing to say is left out:
1. **One line:** how many fields changed, how many are affected and how many links are broken, and the two commits that were compared.
2. **Table of broken links**, always complete.
3. **Table of changes by file**, in the order of GitHub's file list: file and line, what changed, and how many fields it affects.
4. **Graph** of the changed nodes and what they affect.
5. **Table of affected fields** with the severity and the reason (`why`), folded with `<details>` when it is long.
6. **What the graph cannot see:** Looks and user-defined dashboards, and files that could not be read.

Each changed, broken or affected field links to its lines on GitHub at the compared commit. The links work after the branch is pushed. When the Git remote is not on GitHub, the text shows the file and line without a link.

**The graph:**
- Arrows show how the change travels, from the changed field to what uses it. This is the opposite of the edges in the JSON, and a line above the graph says so.
- Fields are grouped in a box for each view. Dashed arrows are `conditional_ref`.
- Status is written in the label (`changed`, `deleted`, `broken`) and not only shown by color, so that it can be read in dark mode and by color-blind reviewers.
- At most 30 boxes, broken ones first. Above that, fields are collapsed into their views. If there are still too many, the text says how many were left out. Nothing is dropped silently.
- Names only appear in quoted labels, and the boxes have generated ids, so no name can break the diagram.

**Rules:**
- The same two commits always give the same text.
- It contains names, files and lines, and never SQL.
- `--out` writes UTF-8. It is recommended over `>` and piping to the clipboard, because a Windows shell can change the encoding.
- The tool does not contact GitHub. A CI job that posts the text and updates its own comment is an optional example, added later.

**In the editor (v0.4):**
- **Copy for pull request** puts this same text on the clipboard. It is the main way to share a change: it can be searched, its fields link to the code, and AI agents can read it.
- **Save as image** writes the graph on screen to a PNG file, for tickets and chats that do not draw Mermaid. The image names the compared commits, or says that it includes uncommitted changes. There is no image export in the command line, because drawing one would need a browser.

**[OPEN]** The longest text and the largest diagram that GitHub accepts are not in its documentation on diagrams. Both are to be tried in a real pull request before v0.3 ships.
