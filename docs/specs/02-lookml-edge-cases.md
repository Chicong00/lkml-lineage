# 02: LookML Edge Cases and Resolver Behavior

Status: **Draft.** Rules marked **[VERIFY]** are assumptions about Looker's behavior that have *not* been checked against the official docs yet. Each one needs a fixture and a doc reference before v0.1 ships.

## 0. Global rule: never crash
Every failure becomes a diagnostic; the scan continues. Parse errors are per file (`lkml` raises `SyntaxError`, verified): the file contributes no nodes, and a diagnostic `LKML-E001` is emitted. Exit code policy is in spec 03.

| Code | Severity | Meaning |
|---|---|---|
| LKML-E001 | error | File failed to parse |
| LKML-E002 | error | `include` matches no file |
| LKML-W001 | warning | Unresolved view/field reference |
| LKML-W002 | warning | `extends` target not found |
| LKML-W003 | warning | Refinement of an object that doesn't exist |
| LKML-W004 | warning | Circular `extends` / `include` |
| LKML-W005 | warning | Same object defined twice (non-refinement) |
| LKML-I001 | info | Liquid/dynamic reference could not be statically resolved |

## 1. Pipeline order
1. Discover files; hash each (cache key).
2. Parse each file independently (parallel-safe, cacheable).
3. Per model: resolve `include` graph (globs, relative, `/abs/from/project/root`, `//remote_dep/...` -> unresolved in v0.x, `I001`-style info).
4. Collect definitions of each view/explore in include order.
5. Apply **refinements** then **extends** (order **[VERIFY]**, see §3).
6. Emit nodes, then resolve references -> edges.
7. Sort and serialize.

## 2. Includes
- Globs `*`, `**`, and `?` supported; matches sorted lexicographically for determinism.
- A view/explore is only visible in a model if its file is reachable via includes from that model file (transitively **[VERIFY]**). Graph nodes for views are project-wide; `explore -> view` edges are only created when the view is in the model's reachable set, else `W001`.
- Include cycles: break at the second visit, emit `W004`.
- `include:` inside a view file is legal; treat the same as a model.
- Remote `manifest.lkml` projects: v0.x parses the manifest, keeps `//project/path` includes as `unresolved` leaf, never fetches.

## 3. `extends` and refinements
`extends` has priority in v0.1: its semantics are verified first and get the most fixtures. Refinements ship in v0.1 in basic form.

**Inherited fields:** every field a child gets from a parent (or overrides) is materialized as a node on the child view (`origin: inherited`, `attrs.inherited_from`) with a field-level `extends` edge to the parent field. `${child.field}` therefore resolves on the child. Multi-level chains (`c extends b extends a`) are resolved transitively and flattened; each hop keeps an edge so impact analysis can walk them.

**[VERIFY] assumptions** (to be confirmed with fixtures + docs):
- `extends: [a, b]`: parent parameters are merged into the child; when two parents set the same parameter, **the later-listed wins** **[VERIFY]**.
- Field-level merge: child fields with the same name override the parent's field **per parameter** (non-listed parameters inherited).
- Refinement `view: +orders`: applied in **include order** across files; multiple refinements stack with later overriding earlier. `final: yes` stops further refinements.
- Refinements apply to the base object **before** extension resolution of objects that extend it **[VERIFY]**.
- `${EXTENDED}` in a refinement/extension substitutes the previous definition's value.
- `extension: required` views are real nodes with `attrs.extension_required: true`; no model explores them directly.

Resolver behavior independent of the above:
- Effective object = fold(definitions, order). We keep **origin tracking per parameter** (which file/line produced the final value) so diff can attribute changes.
- Edges are computed from the *effective* object (e.g. a refinement adding `sql: ${other.x}` yields a `references` edge located in the refinement file).
- Extending a missing object -> `W002`, object kept with whatever it defines.
- Refining a missing object -> `W003`, definitions kept as a stub node `origin: "unresolved"`.
- Extends cycle -> `W004`, cycle edge dropped.
- Explore `extends` and `view` `extends` share the same code path; explore refinements may add joins (new `joins` edges).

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
- `${a.b}` where `a` is a **join alias** in the surrounding explore (`from:`) resolves through the alias to the underlying view. Context (explore) is known only for explore-level constructs (`sql_on`, `sql_always_where`, `access_filter`, `required_joins`). In view-level SQL there is no explore context: `a` must be a view name, else `W001`.
- `dimension_group`: `${created_date}` resolves to the generated field; timeframes/intervals enumerated from `timeframes:` (default set if omitted **[VERIFY]**).
- Unknown suffixes/forms -> best effort, never crash.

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
