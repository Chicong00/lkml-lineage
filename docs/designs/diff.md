# Diff

*Built, except what is marked as for the editor. The [panel](lineage.md#changes) shows the same diff. The [demo](../demo/index.html) shows an earlier version of these rules.*

What counts as a change, how it travels along the links, and what the pull request text contains.

## 1. Definitions
The diff answers one question: **what depends on this change?** Git already shows which text changed, so the diff does not repeat it.

- **added**, **deleted**: the node exists on one side only. Removing `week` from `timeframes` deletes the field `created_week`.
- **modified**: on the *resolved* graph (not text), one of these changed:
  - its links, including a field newly named in `html` or `link`;
  - what decides its value, such as `sql`, `type`, the `filters` of a measure or the `relationship` of a join. This is every parameter except the ones that Looker's documentation lists for display, linking, suggestions, formatting, access and caching (`WITHOUT_EFFECT_ON_VALUES` in `looker_rules.py`).
- **impacted**: an unchanged node downstream of a changed one, within `--depth` (default unlimited).

A change to only a label, a description, or the text of `html` or `link` is not `modified`: nothing depends on it.

Both sides are resolved into full graphs and the graphs are compared. File moves with no semantic change produce an empty diff. The diff never modifies the working tree or index.

**What is compared:**
- The base is the commit where the branch left `--base` (the merge base), as in GitHub's pull request view. Newer commits on `main` therefore never look like changes of the branch.
- While coding, the head is the files on disk. The pull request text compares commits only: its head defaults to `HEAD`, and a warning lists LookML files with uncommitted changes.
- A file that cannot be parsed is reported as unreadable, and the result as incomplete. Its content is taken from the other side, so nothing in it looks deleted or changed.
- Files that git ignores do not count.
- A commit with a `\` in a LookML path is refused: on Windows it could be written outside the temporary folder.

**Not covered:** Looks and user-defined dashboards, because they are not in the code.

## 2. Impact rules
- Impact flows from dependency to dependents over all edges, **except**: a field-level `extends` edge whose child *overrides* the changed parameter (e.g. child redefines `sql`) cuts the chain. An override that uses `${EXTENDED}` does **not** cut it, because the child still contains the parent's definition. Additive parameters (`link`, `filters`, ...) never cut it either. Cutting is decided per parameter, not per field.
- `extends` propagates only from nodes whose **own definition changed**. A child's inherited copy of an unchanged definition is not "changed" just because its parent was impacted; it is impacted only through its own resolved references.
- A change that follows from another one is reported once. Copies of a new or deleted field in child views, the fields of a new or deleted view, and the fields of a new or deleted `dimension_group` carry `part_of` in the JSON and are only counted in the text.
- A link that is only used for display or drilling (`html`, `link`, `drill_fields`, `fields`, ...) or for caching gives `related`, and the change stops there.
- A changed or affected join makes its explore `conditional`, because Looker only uses a join when a query needs it. With `always_join` it is `affected`.
- A tile is linked to the joins its query needs, so a change of another join of its explore does not reach it.
- A tile is `modified` when its query changed, and a dashboard filter when its `default_value` changed. How they look is not compared.
- A native derived table is compared column by column: a new or changed `column` only affects the fields that read it. Its other parts (`filters`, `limit`, ...) affect every field of the view, and how it is stored and rebuilt affects none.
- A parent that is missing from `extends` is a broken link of the child.
- A link that was already broken in the base is not reported again.
- A containing view is `touched` (contains changes), never `modified`, when only its fields changed.
- Deleted node still referenced -> `broken reference`, reported separately from impact.
- A changed view header (e.g. `sql_table_name`, `derived_table`) changes the value of every field in that view. **Not in the demo.**
- Whitespace and SQL comment edits are normalized before hashing and are not `modified`. Comments are kept when the SQL has a `\'` or `\"`, because databases disagree on where such a string ends.

## 3. Severity
The strongest severity wins. It is a fact about the links, not a judgement of the change.

| Severity | Rule |
|---|---|
| `broken` | Hard reference to a deleted or missing node, and everything hard-dependent on it |
| `affected` | Reached from a modified node over hard links |
| `conditional` | The path includes a `conditional_ref`, or a join that only some queries use |
| `related` | Only contains, joins or displays something changed or affected |

Every impacted node carries `why`: the shortest path from a changed node.

## 4. Presentation
**The output states facts and explains nothing:** what changed, what is broken, what is affected, and the path between them. The graph tells the story.

- Summary first: changed, broken and affected counts, then the graph.
- Only changed, broken and affected nodes are drawn, with only those fields inside each view. Unchanged neighbors are optional.
- `related` is not listed. The names of the explores and dashboards are, in one line each.
- A broken object is listed with its broken link, and not again as affected.
- Selecting a node shows its why-path. Selecting an arrow shows its two ends.
- Impact can be grouped by dashboard or explore.

## 5. Pull request text
`diff --format markdown` writes a text that the author pastes into the description of a GitHub pull request. GitHub draws [Mermaid](https://docs.github.com/en/get-started/writing-on-github/working-with-advanced-formatting/creating-diagrams) code blocks in pull requests, so the graph needs no image or extension.

```
lkml-graph diff --base main --format markdown --out lineage.md
```

It has two readers. People look at the graph. AI reviewers such as Copilot read the same content as text, so every object has its full name, file and line written out. Their documentation mentions [pull request descriptions](https://docs.github.com/en/copilot/concepts/agents/code-review) as a source of context and does not mention ordinary comments, so the description is the recommended place.

The parts, in this order. A part with nothing to say is left out:
1. **One line:** the two versions and the counts.
2. **Graph** of what changed, broke and is affected.
3. **Changed**, sorted by file: object, change, code.
4. **Broken links**: object, what is missing, code.
5. **Affected**: the path from the change, and the code. Folded with `<details>` above 10 rows, and always complete.
6. **Explores** and **dashboards**, in one line each.
7. One line that Looks and user-defined dashboards are not included. Files that could not be read are named under the first line.

The code column links to the lines on GitHub at the compared commit, and shows the file and line as text. A deleted object links to the old commit. The links work after the branch is pushed. When the remote `origin` is not on GitHub, there is no link.

**The graph:**
- Arrows go from a change to what uses it. This is the opposite of the links in the JSON, and a line above the graph says so.
- Fields are grouped in a box for each view. Dashed arrows are conditional.
- Status is written in the label and not only shown by color, so that it can be read in dark mode and by color-blind reviewers.
- At most 30 boxes. Above that, there is one box for each view. If there are still too many, the broken and changed ones are kept and the text says how many are shown.
- Names only appear in quoted labels with special characters replaced, and the boxes have generated ids, so no name can break the diagram.

**Rules:**
- The same two commits always give the same text.
- It contains names, files and lines, and never SQL.
- `--out` writes UTF-8. It is recommended over `>` and piping to the clipboard, because a Windows shell can change the encoding.
- The tool does not contact GitHub. A CI job that posts the text and updates its own comment is an optional example, added later.

**In the editor:**
- **Copy for pull request** in the [panel](lineage.md#changes) puts this same text on the clipboard. It is the main way to share a change: it can be searched, its fields link to the code, and AI agents can read it.
- **Save as image** (not built) writes the graph on screen to a PNG file, for tickets and chats that do not draw Mermaid. The image names the compared commits, or says that it includes uncommitted changes. There is no image export in the command line, because drawing one would need a browser.

**[OPEN]** The longest text and the largest diagram that GitHub accepts are not in its documentation on diagrams. Both are to be tried in a real pull request before v0.3 ships.
