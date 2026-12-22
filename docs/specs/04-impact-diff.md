# 04: Git Impact Diff

Status: **Draft.** Ships in v0.4. The [demo](../demo/index.html) implements these rules on a sample project, except where noted.

## 1. Definitions
**modified** = node's attrs/sql_hash/edges changed on the *resolved* graph (not text); **impacted** = unchanged node downstream of a changed one within `--depth` (default unlimited).

Both refs are resolved into full graphs and the graphs are compared. File moves with no semantic change produce an empty diff. The diff never modifies the working tree or index.

## 2. Impact rules
- Impact flows from dependency to dependents over all edges, **except**: a field-level `extends` edge whose child *overrides* the changed parameter (e.g. child redefines `sql`) cuts the chain. An override that uses `${EXTENDED}` does **not** cut it, because the child still contains the parent's definition. Additive parameters (`link`, `filters`, ...) never cut it either. Cutting is decided per parameter, not per field.
- `extends` propagates only from nodes whose **own definition changed**. A child's inherited copy of an unchanged definition is not "changed" just because its parent was impacted; it is impacted only through its own resolved references.
- A new field on a parent appears on every child as an inherited copy: report it once as `added` on the parent, and as `impacted` (not `added`) on children.
- A containing view is `touched` (contains changes), never `modified`, when only its fields changed.
- Deleted node still referenced -> `broken reference`, reported separately from impact.
- A changed view header (e.g. `sql_table_name`, `derived_table`) changes the value of every field in that view. **Not in the demo yet**; needs its own fixture.
- Whitespace and SQL comment edits are normalized before hashing and are not `modified`.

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
