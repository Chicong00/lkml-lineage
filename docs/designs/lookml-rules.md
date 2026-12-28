# LookML rules

*Built, except where noted.*

How the tool reads LookML: `include`, `extends`, refinements, derived tables, references and Liquid. Rules that describe how Looker behaves link to the documentation page that says so. Behavior the documentation does not settle is marked **[OPEN]**: it is not implemented until it has been confirmed in a real Looker instance.

The fixed lists of Looker keywords behind these rules are in one file, [looker_rules.py](../../packages/lkml-graph/src/lkml_graph/looker_rules.py), each with the page that defines it. A keyword that Looker adds later is not understood until it is added there: a new Liquid variable is reported as `I001`, but a new parameter that names a field is missed without a message.

## 0. Global rule: never crash
Every failure becomes a diagnostic; the scan continues. Parse errors are per file: the file contributes no nodes, and one diagnostic `LKML-E001` is emitted with the line of the problem. Exit code policy is in [commands](commands.md).

`LKML-E001` covers every way `lkml` (v1.3.7) can fail, not only its `SyntaxError`: a single `;` (it loops forever), an unexpected `}` (it silently ignores the rest of the file), a missing `;;` or closing quote (`IndexError`), a parameter set twice in one block (`KeyError`), and files that cannot be read or are not UTF-8. Windows line endings and a byte order mark are accepted.

| Code | Severity | Meaning |
|---|---|---|
| LKML-E001 | error | File failed to parse |
| LKML-E002 | error | `include` matches no file, or cannot be resolved |
| LKML-E004 | error | Two fields with the same name in one view, or a set or join defined twice |
| LKML-E005 | error | An object is refined after its `final: yes` refinement |
| LKML-E006 | error | A view has both `sql_table_name` and `derived_table` |
| LKML-W001 | warning | Unresolved view/field reference |
| LKML-W002 | warning | `extends` target not found, or `EXTENDED` with nothing to insert |
| LKML-W003 | warning | Refinement of an object that doesn't exist |
| LKML-W004 | warning | Circular `extends` / `include` |
| LKML-E003 | error | Same view, explore or datagroup name defined twice in one model (non-refinement) |
| LKML-W006 | warning | A model file is included by another file (ignored) |
| LKML-W007 | warning | The order of refinements is undefined, because a wildcard includes them |
| LKML-I001 | info | Liquid/dynamic reference could not be statically resolved |
| LKML-I002 | info | No model includes this file, so Looker does not use it |
| LKML-I003 | info | Looker's documentation does not say what this code means, so it is not linked, or is linked with this note |
| LKML-I004 | info | A reference to another view, in a view that no explore uses, cannot be resolved |

## 1. Pipeline order
1. Discover files; hash each (cache key).
2. Parse each file independently (parallel-safe, cacheable).
3. Per model: resolve `include` graph (globs, relative, `/abs/from/project/root`, `//remote_dep/...` -> unresolved in v0.x, `I001`-style info).
4. Collect definitions of each view/explore in include order.
5. Apply `extends` and refinements in the order described in §3.
6. Emit nodes, then resolve references -> edges.
7. Sort and serialize.

## 2. Includes
**From Looker's documentation** ([include](https://docs.cloud.google.com/looker/docs/reference/param-model-include), [importing projects](https://docs.cloud.google.com/looker/docs/importing-projects), [view](https://docs.cloud.google.com/looker/docs/reference/param-view-view), [explore](https://docs.cloud.google.com/looker/docs/reference/param-explore-explore), read 2026-12-22):
- `include` works in model, view and explore files, and it is transitive: everything in the included file is added to the including file, after that file's own includes are resolved.
- Paths: `PATH` and `./PATH` start from the current file's folder, `../PATH` from its parent folder, `/PATH` from the project root, `//NAME/PATH` from the root of the imported project `NAME`.
- `*` matches within one folder level and `**` matches any depth. The `.lkml` and `.lookml` endings can be left out. Paths are case sensitive.
- Only projects listed in the manifest can be imported. A model file cannot be included from another project.
- View names must be unique within a model, and so must explore names. A duplicate is an error in Looker, including when one copy comes from an imported project. Two different models may each have their own `orders` view.
- **[OPEN]** The order in which wildcard matches are included is not documented. It only matters for refinements, where Looker says not to use wildcards.

- When an imported file has its own includes, they are resolved in its own project before the file is passed on. We read this as: `/` and the manifest are those of the project the file lives in.
- **[OPEN]** Including a model file in another model file. One page says it is not possible, another only calls it bad practice.

**Our behavior:**
- Files are collected depth first: a file's includes come before the file itself. Each file is collected once per model, at its first place in that order.
- Wildcard matches are sorted so the output is always the same. If an object is refined in several files and a wildcard matching several files led to one of them, that refinement gets `W007`, because Looker does not define which one wins.
- A file that is a link to somewhere outside its project is not read and gets `E001`, also `manifest.lkml` and `manifest_lock.lkml`. Then nothing can be imported through them. This is a rule of lkml-graph, not of Looker: the link could lead to any file on the computer.
- An included model file is ignored and reported as `W006`, except when a wildcard in a model matches that model itself.
- Files that include each other are reported as `W004` when both includes name the file directly. Wildcards often match back by accident, so those are not reported.
- `**` must be a whole folder name (`/views/**/*.view`). Anything else is `E002`, because its meaning is not documented.

**Imported projects** are downloaded by `lkml-graph deps` ([commands](commands.md)), never during a scan:
- The version of a `remote_dependency` is the commit in `manifest_lock.lkml`, or `ref` when that is a full commit SHA. With neither, or when the two files disagree, the command stops: we never pick a version.
- Only `https://`, `ssh://` and `user@host:path` addresses are accepted, as in Looker. Git's other transports can run commands, and the address comes from the repository being scanned.
- A `local_dependency` has no address. The user gives its folder with `--local NAME=PATH`.
- Files are named `//shared/views/orders.view.lkml` in locations and diagnostics.

## 3. `extends` and refinements
`extends` has priority in v0.1: its semantics are verified first and get the most fixtures. Refinements ship in v0.1 in basic form.

**Inherited fields:** every field a child gets from a parent (or overrides) is materialized as a node on the child view (`origin: inherited`, `attrs.inherited_from`) with a field-level `extends` edge to the parent field. `${child.field}` therefore resolves on the child. Multi-level chains (`c extends b extends a`) are resolved transitively and flattened; each hop keeps an edge so impact analysis can walk them.

**Verified against Looker's documentation** ([extends](https://cloud.google.com/looker/docs/reusing-code-with-extends), [refinements](https://cloud.google.com/looker/docs/lookml-refinements), read 2026-12):
- **Conflicts:** an extending object wins over the object it extends, parameter by parameter. Parameters the child does not set are inherited.
- **Several parents:** in `extends: [a, b]`, the item listed **last** wins a conflict. In a chain (`c` extends `b` extends `a`) the most derived object wins.
- **Additive parameters** combine child and parent values instead of overriding: for fields `action`, `filters`, `link`; for parameters `allowed_value`; for derived tables `bind_filters`, `dev_filters`, `filters`, `sorts`; for views `extends`; for explores `access_filter`, `aggregate_table`, `extends`, `join`, `query`. So a child explore keeps its parent's joins and adds its own.
- **`${EXTENDED}`** inside `sql` inserts the parent's `sql` into the child's. The child therefore *depends on* the parent's definition (a `references` edge to the parent field), and an override that uses it does **not** stop a change from flowing through. `EXTENDED*` does the same for lists such as `fields`.
- **`sql_table_name`:** it is inherited like any other parameter. A view with neither `sql_table_name` nor `derived_table` uses its own name as the table name.
- **Required extension:** `extension: required` objects cannot be used on their own. They are real nodes with `attrs.extension_required: true`.
- **Models** cannot be extended.
- **Refinement order:** refinements apply in the order their files are included (last wins), and top to bottom within a file (last wins). `final: yes` makes it an error for a later refinement to exist.
- **`extends` in a refinement** adds to the object's `extends` list instead of replacing it. For one object, Looker applies in this order, each step overriding the last: its own `extends`, `extends` added by refinements, the object itself, then its refinements.
- Looker advises against wildcard includes when you use refinements, because the order depends on the includes.

**Confirmed in Looker (2026-12-22), not in the documentation:** a view that extends a refined view also gets the refinements, including one written *below* the child. So all refinements of a parent are applied before any child copies it. Tested with every view in one file.

**Confirmed in Looker (2026-12-22), not in the documentation:** when parent and child both have the same `join`, it is merged parameter by parameter, like a field. When both have `always_filter`, the filters of both apply.

**Field names** are shared by dimensions, measures, filters and parameters: two with the same name in one view is an error in Looker ([source](https://docs.cloud.google.com/looker/docs/best-practices/error-redefinition-of-field)).

**Explore with both `view_name` and `from`** (usually after `extends`): `from` is the view that is used, `view_name` is the name in references ([source](https://docs.cloud.google.com/looker/docs/best-practices/how-to-troubleshoot-advanced-extends-use-cases)).

**[OPEN]** How other nested blocks combine when parent and child both have them: the same `aggregate_table` or `query` name, `explore_source`, `conditionally_filter`, `case`, or `link` in a `dimension_group`. Also `EXTENDED` inside a refinement. We merge a single block parameter by parameter, replace repeated ones, and report `I003` at every place where this happens.

**Our behavior:**
- Every value keeps its **origins**: the definitions it was written in, with file and lines, the winning one last. A value built with `EXTENDED` has the parent's origins too.
- `extends`, `extension` and `final` describe the object itself, so a child does not get them.
- A value that arrives twice through a shared ancestor is kept once.
- **[OPEN]** Looker's documentation says that the file of a child view must `include` the file of its parent ([source](https://docs.cloud.google.com/looker/docs/reference/param-view-extends)). In a test (2026-12-24), Looker reported "Could not find a view named ..." until that `include` was added. Whether it is also an error when the model includes both files is not confirmed, so it is not reported.
- Extending a missing object -> `W002`; the object keeps whatever it defines.
- Refining a missing object -> `W003`; the refinement is ignored.
- Extends cycle -> `W004` once; the `extends` that closes the cycle is dropped.
- The same view or explore defined twice in a model -> `E003`; the first is used.
- Views and explores share the same code path.

## 4. Derived tables, PDTs, NDTs
| Case | Node | Edges |
|---|---|---|
| `sql_table_name: schema.tbl` | `table:schema.tbl` | view `derives_from` table |
| `derived_table: { sql: ... }`, also `sql_create` and `create_process` | view (`derived_table_kind: sql`) | `derives_from` -> each `${other_view.SQL_TABLE_NAME}` referenced; plain table names in SQL are **not** parsed in v0.x (v2) |
| `derived_table: { explore_source: x {...} }` (NDT) | view (`native`) | `derives_from` -> explore `x`; `references` -> the explore's fields it names (see below) |
| PDT (`datagroup_trigger`, `sql_trigger_value`, `interval_trigger`, `persist_for`) | kind `pdt` | same as above; `datagroup_trigger` -> `references` datagroup node (§10); `sql_trigger_value` stored as hash |
| PDT -> PDT chains | | emerge from `${other.SQL_TABLE_NAME}`; cycles -> `W004` |
| `${TABLE}.col` | | only in a native derived table: `references` -> the explore field that the column contains (see below). Otherwise no edge: the view already `derives_from` its table (column-level is v2) |
`SQL_TABLE_NAME` is recognised exactly as written, and the name before it is a view, not an alias.

**Native derived tables** ([explore_source](https://docs.cloud.google.com/looker/docs/reference/param-view-explore-source), [native derived tables](https://docs.cloud.google.com/looker/docs/creating-ndts), read 2026-12-24):
- The view `references` every field of the explore named in `column`, `filters`, `dev_filters`, `sorts`, `expression_custom_filter` and the `to_field` of `bind_filters`. Names mean what they mean in that explore.
- `column: id {}` without `field` means `<explore name>.id`. If the explore's view has another name there (`view_name`), the documentation does not say what it means: `I003`.
- `from_field` of `bind_filters` is a `conditional_ref`, because the documentation says it is the same as `{% condition %}`.
- **A field of the view `references` the explore fields that it reads through a column**, with `via: ["column"]`, so a change reaches the exact field and not only the view:
  - `${TABLE}.<column>` reads that column. The column can be quoted.
  - A dimension or measure without `sql` reads the column [that has its name](https://docs.cloud.google.com/looker/docs/reference/param-field-sql), except `type: count`, `list`, `period_over_period`, `location`, `distance` and `duration`.
  - A `derived_column` contains the columns that its SQL names. These are names on their own, outside strings and comments, that are exactly the name of a `column`.
- Not documented, so `I003` and no link: a column that the table does not have (including one that only differs in upper and lower case), a `dimension_group` without `sql` that has the name of a column, a `${...}` in a `derived_column`, and a `derived_column` that uses another one.
- A derived table written in SQL has no such links: its columns are v2.

A view with both `sql_table_name` and `derived_table` is `E006`. When one of them arrives through `extends`, the documentation does not say which is used: both are linked, with `I003`.

## 5. References (`${...}`)
Grammar: `${view.field}`, `${field}` (same view), `${TABLE}`, `${view.SQL_TABLE_NAME}`.
- `${field}` resolves within the **effective** view (including inherited fields from extends/refinements).
- `${a.b}`: `a` is the name the view has **inside an explore**, for view-level SQL as well as `sql_on`. With `join: customer { from: person }`, `${customer.id}` means `person.id` ([from for joins](https://docs.cloud.google.com/looker/docs/reference/param-explore-join-from)). A view-level reference is therefore resolved once per explore that uses the view. If an explore has no join named `a`, Looker reports "Unknown or inaccessible field" for that explore ([source](https://docs.cloud.google.com/looker/docs/best-practices/flows/error-unknown-or-inaccessible-field)), and we emit `W001` naming the explore.
- An explore's own base view is named by `view_name` if set. With `from`, fields are referenced by the explore's name instead ([from for explores](https://docs.cloud.google.com/looker/docs/reference/param-explore-from)).
- `${field::type}` (for example `${created_date::date}`) refers to `field`; the type is only a cast ([source](https://docs.cloud.google.com/looker/docs/sql-and-referring-to-lookml)).
- `dimension_group` ([source](https://docs.cloud.google.com/looker/docs/reference/param-field-dimension-group)):
  - `type: time` generates `<name>_<timeframe>`, except `yesno`, which is referenced as `${<name>}`.
  - `type: duration` generates `<plural interval>_<name>`, for example `days_since_event`. Without `intervals`, all of them are generated: second, minute, hour, day, week, month, quarter, year.
  - `type: time` without `timeframes` generates 18 fields: date, day_of_month, day_of_week, day_of_week_index, day_of_year, hour, hour_of_day, minute, month, month_name, month_num, quarter, quarter_of_year, time, time_of_day, week, week_of_year, year. The page also says "every timeframe option" is added, but a test in Looker (2026-12-22) showed exactly these 18.
  - `${<name>_raw}` also works when `timeframes` is omitted, although `raw` is never shown in an explore: the LookML Validator accepted it (2026-12-22).
- Any other form is reported as `W001`, never guessed.
- `${...}` is read from every parameter whose name starts with `sql`.
- These parameters name a field directly, as `field` or `view.field`: measure `filters`, `required_fields`, `order_by_field` (may name a `dimension_group`), `list_field`, `label_from_parameter`, `suggest_dimension`. With `suggest_explore`, the name belongs to that explore.
- A field that an explore leaves out with `fields:` (§10) is not checked in that explore, which is [Looker's advice](https://docs.cloud.google.com/looker/docs/best-practices/flows/error-unknown-or-inaccessible-field) for avoiding a broken link.
- `extension: required` objects may be incomplete, so their unresolved references are not reported. Their children are checked.
- One broken reference is reported once, on the line where it is written, however many children inherit it.
- A view's own name does not work in an explore that joins it under another name. Looker reports "Inaccessible view" (confirmed 2026-12-22), and we emit `W001`.
- A working `${...}` inside a SQL comment is linked and marked `in_sql_comment`.
- If no explore uses the view, `${other.field}` gets `I004` and no edge.

**[OPEN]**, reported as `I003`:
- A broken `${...}` inside a SQL comment.
- A name without a view in explore-level SQL, in `access_filter`, or in `suggest_dimension` next to `suggest_explore`.
- Fields of a `dimension_group` without a `type`, or with a type other than `time` and `duration`.

## 6. Liquid / conditional refs
Based on Looker's [Liquid variable reference](https://docs.cloud.google.com/looker/docs/liquid-variable-reference), [templated filters](https://docs.cloud.google.com/looker/docs/templated-filters) and [parameter](https://docs.cloud.google.com/looker/docs/reference/param-field-parameter) pages, read 2026-12-22.

**Where Liquid is read:** parameters that start with `sql`, at any level; and in fields `html`, `description`, `label`, `view_label`, `group_label`, `group_item_label`, `link` and `action`. Looker does not support it in the labels of views, explores and joins.

| Form | Edge |
|---|---|
| `view.field._value`, `field._value`, and the other field variables, such as `_rendered_value` and `_parameter_value` | `conditional_ref` to the field |
| `view.field._in_query`, `view.field._is_selected`, `view.field._is_filtered` | `conditional_ref` to the field |
| `view._in_query` | `conditional_ref` to the view |
| `{% parameter x %}`, `{% condition x %}`, `{% date_start x %}`, `{% date_end x %}`, with or without a view name | `conditional_ref` to the field |
| `_filters['view.field']`, `row['view.field']` | `conditional_ref` to the field |
| `value` | `conditional_ref` to the field called `value`, if the view has one: Looker then uses it. Otherwise none |
| `_user_attributes`, `_localization`, `_model._name`, `_query...`, `rendered_value`, and names set with `assign`, `capture` or `for` | none |
| `${...}` inside `if`, `unless`, `case` or `for` | `conditional_ref`, because it only applies when the branch is taken |
| Anything else | none, reported as `I001` |

- View names mean the same as in `${view.field}` (§5). A name without a view is a field of the same view.
- `view.field._in_query` gives an unresolved edge and `W001` when the view has no such field: the LookML Validator warns "Variable not found" (confirmed 2026-12-24).
- Any other Liquid name that does not exist gives an unresolved edge and `I001`: the documentation does not say when Looker treats it as a problem. A broken `${...}` is `W001`, also inside a branch.
- A field that uses its own value, such as `{{ id._value }}` in `id`, gets no edge.
- Code in `{% comment %}` and `{% raw %}` is skipped.

Rule of thumb: **hard `references`** = always part of the compiled SQL; **`conditional_ref`** = depends on runtime context. Selectors can include/exclude each kind.

## 7. Joins (explore)
- `join: x { from: y }` -> join node `...explore:e.join:x`, `joins` edge to view `y` (else to view named `x`).
- `sql_on` -> `references` from the join node to the fields involved; `relationship`, `type` in attrs.
- `foreign_key` -> `references` to that field (without a view name: in the base view) and to the primary key of the joined view.
- `always_filter` names without a view belong to the base view.
- `view_name:` in `explore` sets the base view (default = explore name).
- Two joins of the same view with different aliases are two join nodes pointing to one view.
- `aggregate_table` ([source](https://docs.cloud.google.com/looker/docs/reference/param-explore-aggregate-table)) and `query` ([source](https://docs.cloud.google.com/looker/docs/reference/param-explore-query)) -> `references` from the explore to the fields in `dimensions`, `measures`, `pivots`, `filters` and `sorts`. They store or suggest a query and do not change the explore, so a changed field makes the explore `related`. A deleted one is a broken link, at the line that names it.
  - In `aggregate_table`, a name without a view belongs to the base view, as in the example of [`increment_key`](https://docs.cloud.google.com/looker/docs/reference/param-view-increment-key). The page of `query` only shows names with a view, so there it is `I003`.
  - Of the `materialization`, `datagroup_trigger` and `increment_key` (a dimension of the base view) are links, and `${view.SQL_TABLE_NAME}` in `sql_trigger_value`. Other `${}` there is `I003`. `partition_keys`, `cluster_keys`, `sortkeys`, `indexes` and `distribution` name columns of the stored table, so they are not links.
- `always_join` ([source](https://docs.cloud.google.com/looker/docs/reference/param-explore-always-join)) -> `references` from the explore to those join nodes. Every query uses these joins, so a change of one makes the explore `affected`, not `conditional`. The page calls the values view names and its examples use the name of the join. The name of a view whose join has another name is therefore `I003`.
- `required_joins` -> `references` to those join nodes. `fields:` decides which fields are checked (§5).
- `symmetric_aggregates`: not modeled, because it affects how measures are computed, not lineage.

## 8. Determinism details
- Duplicate edges (same source/kind/target) are merged; `ordinal` and sorted `locations` retained.
- Floats/ints stable; booleans from `yes/no` normalized to JSON booleans.
- Sorting uses codepoint order, not locale.

## 9. Fixtures planned (one tiny project each, `tests/fixtures/edge_cases/`)
`extends_single`, `extends_multi`, `extends_chain` (3 levels), `extends_override_field`, `extends_explore`, `extends_required`, `extends_cycle`, `refine_stack`, `refine_final`, `refine_missing`, `include_glob`, `include_cycle`, `pdt_chain`, `ndt_explore_source`, `dimension_group_refs`, `join_alias_from`, `liquid_conditional`, `unresolved_ref`, `syntax_error`, `manifest_remote`.

All fixtures are synthetic. Never commit LookML from a real project, even if sanitized.

## 10. Sets, field lists and datagroups
Based on Looker's pages on [set](https://docs.cloud.google.com/looker/docs/reference/param-view-set), `drill_fields` for [fields](https://docs.cloud.google.com/looker/docs/reference/param-field-drill-fields) and [views](https://docs.cloud.google.com/looker/docs/reference/param-view-drill-fields), `fields` for [explores](https://docs.cloud.google.com/looker/docs/reference/param-explore-fields) and [joins](https://docs.cloud.google.com/looker/docs/reference/param-explore-join-fields), and [datagroup](https://docs.cloud.google.com/looker/docs/reference/param-model-datagroup), read 2026-12-24.

- A `set` is a node. Its fields and sets, and everything named in `drill_fields` and `fields`, are `references` edges. `-name` is an edge with `attrs.excluded`.
- `name*` is a set of the same view, `view.name*` a set of another one. A missing field or set is `W001`.
- `drill_fields` of a view applies to all its measures without their own. The edge starts at the view.
- A set may name fields of a view that is not joined in every explore: Looker only needs the join where the set is used. So it is `W001` only when the name works in no explore. Whether each use of the set has the join is not checked.
- **In an explore**, `fields` needs names with a view (otherwise `I003`), `view*` is every field of that view, and `ALL_FIELDS*` is everything, so it gets no edge.
- **In a join**, `fields` can only name fields of that join (otherwise `W001`), and `fields: []` leaves all of them out.
- **[OPEN]** `ALL_FIELDS*` in a set or in `drill_fields`: these pages do not describe it, so it is `I003` and not linked.
- A `datagroup` is a node of the model whose includes reach it. `datagroup_trigger`, and `persist_with` of an explore, are edges to it. `persist_with` of the model is the default for its explores, so its edge starts at the model.
- A datagroup that is not in the model is `W001`. `persist_with` set more than once for one model is **[OPEN]**: all are linked, with `I003`.
- Not linked yet: fields named in `test`.

## 11. Dashboards
Based on Looker's pages on [dashboards](https://docs.cloud.google.com/looker/docs/reference/param-lookml-dashboard), [tiles](https://docs.cloud.google.com/looker/docs/reference/param-lookml-dashboard-element) and [building dashboards](https://docs.cloud.google.com/looker/docs/building-lookml-dashboards), read 2026-12-27.

**Reading the file**
- A `.dashboard.lookml` file is YAML, with a list of `- dashboard: name`. It is read with PyYAML, which only returns its text and line numbers. Nothing in the file is run.
- A file that is not valid YAML, sets a parameter twice in one block, or repeats a part with a YAML alias (`*name`) is `E001`.
- Views, explores and models in the old YAML format are still not supported (`E001`).
- A dashboard belongs to every model that includes it, and [must be included](https://docs.cloud.google.com/looker/docs/building-lookml-dashboards) in one. Otherwise its file is `I002`.

**Links of a tile**
- To its `explore`. Without `model`, that is the model the dashboard is in. A tile can use an explore of another model of the project. A model that is not in the project is `I001`.
- To the fields in `fields`, `dimensions`, `measures`, `pivots`, `fill_fields`, `subtotals`, `hidden_fields`, `sorts`, `filters`, `listen` and `filter_expression`. A field is named `view.field`, and the view has the name it has in the explore. A missing field or explore is `W001`.
- To the fields in `dynamic_fields`: `based_on`, `args`, `filters` and [expressions](https://docs.cloud.google.com/looker/docs/creating-looker-expressions), where `:total` and `:row_total` can follow a field. The names these entries define can be used in the rest of the tile, and are not linked.
- To the dashboard filters in `listen`, written as `filter name: view.field`.
- To the joins that the query needs: those of its fields, and those that `${view.field}` names in the code of these fields or in `sql_on`. With this syntax Looker needs no [`required_joins`](https://docs.cloud.google.com/looker/docs/reference/param-explore-join-required-joins). Joins in `required_joins` are followed too.
- Each query in `merged_queries` has an explore, fields and `listen` of its own.

**Links of a dashboard filter:** to its `explore` and `field`, and to the filters in `listens_to_filters`. They choose what the filter suggests, so they cannot change a value.

**`extends`** works as in §3: tiles of the parent are [included](https://docs.cloud.google.com/looker/docs/reusing-code-with-extends).

**The documentation does not say**, so it is `I003`:
- how filters of parent and child combine, and how a tile combines with one of the same name in the parent. Both are used here, and the child wins;
- a field without a view that is not in `dynamic_fields`;
- a tile that names fields but no explore, or listens to a filter that the dashboard does not have;
- a field in `join_fields` that none of the merged queries selects;
- `hidden_pivots`, when it is not empty.

`@{constant}` in `model` or `explore` is not resolved yet, and is `I001`.
