# 02: LookML Edge Cases and Resolver Behavior

Status: **Draft.** Rules that describe how Looker behaves link to the documentation page that says so. Behavior the documentation does not settle is marked **[OPEN]**: it is not implemented until it has been confirmed in a real Looker instance.

## 0. Global rule: never crash
Every failure becomes a diagnostic; the scan continues. Parse errors are per file: the file contributes no nodes, and one diagnostic `LKML-E001` is emitted with the line of the problem. Exit code policy is in spec 03.

`LKML-E001` covers every way `lkml` (v1.3.7) can fail, not only its `SyntaxError`: a single `;` (it loops forever), an unexpected `}` (it silently ignores the rest of the file), a missing `;;` or closing quote (`IndexError`), a parameter set twice in one block (`KeyError`), and files that cannot be read or are not UTF-8. Windows line endings and a byte order mark are accepted.

| Code | Severity | Meaning |
|---|---|---|
| LKML-E001 | error | File failed to parse |
| LKML-E002 | error | `include` matches no file, or cannot be resolved |
| LKML-E004 | error | Two fields with the same name in one view, or a set or join defined twice |
| LKML-E005 | error | An object is refined after its `final: yes` refinement |
| LKML-W001 | warning | Unresolved view/field reference |
| LKML-W002 | warning | `extends` target not found, or `EXTENDED` with nothing to insert |
| LKML-W003 | warning | Refinement of an object that doesn't exist |
| LKML-W004 | warning | Circular `extends` / `include` |
| LKML-E003 | error | Same view or explore name defined twice in one model (non-refinement) |
| LKML-W006 | warning | A model file is included by another file (ignored) |
| LKML-W007 | warning | The order of refinements is undefined, because a wildcard includes them |
| LKML-I001 | info | Liquid/dynamic reference could not be statically resolved |
| LKML-I002 | info | No model includes this file, so Looker does not use it |
| LKML-I003 | info | Two definitions combine in a way Looker does not document |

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
- An included model file is ignored and reported as `W006`, except when a wildcard in a model matches that model itself.
- Files that include each other are reported as `W004` when both includes name the file directly. Wildcards often match back by accident, so those are not reported.
- `**` must be a whole folder name (`/views/**/*.view`). Anything else is `E002`, because its meaning is not documented.

**Imported projects** are downloaded by `lkml-graph deps` (spec 03), never during a scan:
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
- Extending a missing object -> `W002`; the object keeps whatever it defines.
- Refining a missing object -> `W003`; the refinement is ignored.
- Extends cycle -> `W004` once; the `extends` that closes the cycle is dropped.
- The same view or explore defined twice in a model -> `E003`; the first is used.
- Views and explores share the same code path.

## 4. Derived tables, PDTs, NDTs
| Case | Node | Edges |
|---|---|---|
| `sql_table_name: schema.tbl` | `table:schema.tbl` | view `derives_from` table |
| `derived_table: { sql: ... }` | view (`derived_table_kind: sql`) | `derives_from` -> each `${other_view.SQL_TABLE_NAME}` referenced; plain table names in SQL are **not** parsed in v0.x (v2) |
| `derived_table: { explore_source: x {...} }` (NDT) | view (`native`) | `derives_from` -> explore `x`; plus `references` -> fields named in `column:`, `derived_column`, `filters` |
| PDT (`datagroup_trigger`, `sql_trigger_value`, `persist_for`) | kind `pdt` | same as above; `datagroup_trigger` -> `references` datagroup node; `sql_trigger_value` stored as hash |
| PDT -> PDT chains | | emerge from `${other.SQL_TABLE_NAME}`; cycles -> `W004` |
| `${TABLE}.col` | | `references` to the *view's own* table (v0.x: view -> table edge only, column-level is v2) |
`SQL_TABLE_NAME` is recognised case-insensitively as a special token.

## 5. References (`${...}`)
Grammar: `${view.field}`, `${field}` (same view), `${TABLE}`, `${view.SQL_TABLE_NAME}`, `${view.field._in_query}` etc. (suffix ignored for resolution, stored in attrs).
- `${field}` resolves within the **effective** view (including inherited fields from extends/refinements).
- `${a.b}`: `a` is the name the view has **inside an explore**, for view-level SQL as well as `sql_on`. With `join: customer { from: person }`, `${customer.id}` means `person.id` ([from for joins](https://docs.cloud.google.com/looker/docs/reference/param-explore-join-from)). A view-level reference is therefore resolved once per explore that uses the view. If an explore has no join named `a`, Looker reports "Unknown or inaccessible field" for that explore ([source](https://docs.cloud.google.com/looker/docs/best-practices/flows/error-unknown-or-inaccessible-field)), and we emit `W001` naming the explore.
- An explore's own base view is named by `view_name` if set. With `from`, fields are referenced by the explore's name instead ([from for explores](https://docs.cloud.google.com/looker/docs/reference/param-explore-from)).
- `${field::type}` (for example `${created_date::date}`) refers to `field`; the type is only a cast ([source](https://docs.cloud.google.com/looker/docs/sql-and-referring-to-lookml)).
- `dimension_group` ([source](https://docs.cloud.google.com/looker/docs/reference/param-field-dimension-group)):
  - `type: time` generates `<name>_<timeframe>`, except `yesno`, which is referenced as `${<name>}`.
  - `type: duration` generates `<plural interval>_<name>`, for example `days_since_event`. Without `intervals`, all of them are generated: second, minute, hour, day, week, month, quarter, year.
  - `type: time` without `timeframes` generates 18 fields: date, day_of_month, day_of_week, day_of_week_index, day_of_year, hour, hour_of_day, minute, month, month_name, month_num, quarter, quarter_of_year, time, time_of_day, week, week_of_year, year. The page also says "every timeframe option" is added, but a test in Looker (2026-12-22) showed exactly these 18.
  - **[OPEN]** Whether `${<name>_raw}` works when `timeframes` is omitted. `raw` is never shown in an explore, so that test could not tell.
- Any other form is reported as `W001`, never guessed.

## 6. Liquid / conditional refs
Detected inside SQL, `html`, `label`, `link`, `required_access_grants`, `sql_always_where`:
- `{{ view.field._value }}`, `{{ _filters['view.field'] }}`, `_user_attributes` -> `conditional_ref` (target field if it resolves; user attributes ignored).
- `{% parameter view.p %}`, `{% condition view.f %}`, `{% if view.f._in_query %}` -> `conditional_ref`.
- `${...}` **inside** a Liquid `{% if %}` block -> `conditional_ref` (not `references`), because it only applies when the branch is taken.
- Anything else templated with dynamic names (`{{ var }}`) -> `LKML-I001`, no edge.
Rule of thumb: **hard `references`** = always part of the compiled SQL; **`conditional_ref`** = depends on runtime context. Selectors can include/exclude each kind.

## 7. Joins (explore)
- `join: x { from: y }` -> join node `...explore:e.join:x`, `joins` edge to view `y` (else to view named `x`).
- `sql_on` / `foreign_key` -> `references` from the join node to the fields involved; `relationship`, `type` in attrs.
- `view_name:` in `explore` sets the base view (default = explore name).
- Two joins of the same view with different aliases are two join nodes pointing to one view.
- `required_joins` / `fields:` sets -> attrs only in v0.x.
- `symmetric_aggregates`: not modeled, because it affects how measures are computed, not lineage.

## 8. Determinism details
- Duplicate edges (same source/kind/target) are merged; `ordinal` and sorted `locations` retained.
- Floats/ints stable; booleans from `yes/no` normalized to JSON booleans.
- Sorting uses codepoint order, not locale.

## 9. Fixtures planned (one tiny project each, `tests/fixtures/edge_cases/`)
`extends_single`, `extends_multi`, `extends_chain` (3 levels), `extends_override_field`, `extends_explore`, `extends_required`, `extends_cycle`, `refine_stack`, `refine_final`, `refine_missing`, `include_glob`, `include_cycle`, `pdt_chain`, `ndt_explore_source`, `dimension_group_refs`, `join_alias_from`, `liquid_conditional`, `unresolved_ref`, `syntax_error`, `manifest_remote`.

All fixtures are synthetic. Never commit LookML from a real project, even if sanitized.
