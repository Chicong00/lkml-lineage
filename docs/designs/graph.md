# Graph

*Built, except where noted. Schema version `1`. It can still change before the first release.*

What a node and a link are, how ids are made, and the JSON that `lkml-graph scan --out` writes.

The same format as a [JSON Schema](../../packages/lkml-graph/src/lkml_graph/graph.schema.json) (draft 2020-12), for programs and AI agents that read the graph. It is part of the installed package. It describes every property, kind and attribute that the tool writes today, and accepts unknown ones (principle 4).

## 1. Principles
1. **Deterministic**: same input files -> byte-identical JSON (sorted keys, sorted arrays, `\n` line endings, no timestamps, no absolute paths, no coordinates).
2. **Definition vs usage**: a field is identified by where it is *defined* (view), never by the explore alias that uses it. Explore aliases are separate nodes (`join` scope), linked by edges.
3. **Never crash on bad input**: unresolved references become `unresolved` edges/diagnostics (see [LookML rules](lookml-rules.md)).
4. **Forward-compatible**: unknown node/edge `kind` values must be ignored by consumers; `schema_version` bumps only on breaking changes.

## 2. Top-level document
```json
{
  "schema_version": 1,
  "tool_version": "0.1.0",
  "project": { "root": ".", "manifest": "manifest.lkml|null" },
  "nodes": [ /* sorted by id */ ],
  "edges": [ /* sorted by (source, kind, target, ordinal) */ ],
  "diagnostics": [ /* sorted by (file, line, code) */ ]
}
```
`project.root` is always `.`; all paths are relative to it with `/` separators.

## 3. Node
```json
{
  "id": "model:sales.view:orders.dimension:id",
  "kind": "dimension",
  "name": "id",
  "parent": "model:sales.view:orders",
  "source_location": { "file": "views/orders.view.lkml", "start_line": 4, "end_line": 7 },
  "attrs": { "type": "number", "primary_key": true, "hidden": false },
  "origin": "defined"
}
```
| field | rule |
|---|---|
| `id` | See §5. Globally unique. |
| `kind` | `model`, `explore`, `join`, `view`, `pdt`, `dimension`, `dimension_group`, `measure`, `parameter`, `filter`, `set`, `datagroup`, `dashboard`, `tile`, `dashboard_filter`, `table`, `unresolved` (the missing end of a broken link), reserved: `column` (v2). |
| `parent` | Containing node id or `null` (field->view, set->view, join->explore, view->model, explore->model, datagroup->model, dashboard->model, tile and dashboard filter->dashboard). |
| `source_location` | `file`, `start_line` (1-based), `end_line` (see §4). `null` for `table` and `unresolved`. Refined views and explores carry `extra_locations: [...]`, one per refinement, in the order they apply. |
| `attrs` | Kind-specific, small, whitelisted: the JSON Schema lists them all. Never raw SQL (diff noise); SQL stored as `sql_hash`, over all `sql*` parameters with whitespace collapsed. |
| `origin` | `defined` \| `inherited` (field materialized on a child view via `extends`; `attrs.inherited_from` = parent field id) \| `generated` (e.g. `created_date` from a `dimension_group`) \| `unresolved` (placeholder for a missing target). |

`pdt` = a `view` with `derived_table` AND a persistence trigger (`datagroup_trigger`, `sql_trigger_value`, `interval_trigger`, `persist_for`). A derived table without persistence stays `view` with `attrs.derived_table_kind: "sql"|"native"`.

## 4. source_location and end_line
`end_line` is the line of the closing brace, so comments between two blocks belong to neither. `lkml`'s syntax tree (v1.3.7) has no line number for closing braces, but its tokens do. The parser pairs `{` with `}` in the token stream, where braces inside `;;` bodies, quoted strings and comments are already excluded.

## 5. Deterministic IDs
Grammar: `<kind>:<name>` joined by `.` along the parent chain. Names are kept exactly as written in the LookML.

| entity | id |
|---|---|
| model | `model:sales` (from `sales.model.lkml`) |
| view | `model:sales.view:orders` (views are model-scoped, like explores) |
| field | `model:sales.view:orders.dimension:id`, `model:sales.view:orders.measure:total`, `model:sales.view:orders.dimension_group:created`, `model:sales.view:orders.parameter:p` |
| set | `model:sales.view:orders.set:detail` |
| generated field | `model:sales.view:orders.dimension:created_date` (origin `generated`, edge `derives_from` its group) |
| explore | `model:sales.explore:orders` (explores are model-scoped; same name in two models -> two nodes) |
| join (alias in explore) | `model:sales.explore:orders.join:customers` |
| physical table | `table:public.orders` (`sql_table_name`, whitespace collapsed; `attrs.dynamic: true` when it contains Liquid) |
| datagroup | `model:sales.datagroup:daily` |
| dashboard | `model:sales.dashboard:overview` |
| tile, dashboard filter | `model:sales.dashboard:overview.tile:Net Revenue`, `model:sales.dashboard:overview.dashboard_filter:Date`. A tile without a name has its place: `tile:#2` |
| unresolved | `model:sales.unresolved:view:foo` |
Rules: ids never contain file paths or line numbers (moving a view between files must not change its id). A view refined in N files is **one** node in each model.

## 6. Edge
```json
{ "source": "model:sales.view:orders.measure:total", "target": "model:sales.view:orders.dimension:amount",
  "kind": "references", "ordinal": 0,
  "source_location": { "file": "views/orders.view.lkml", "start_line": 10, "end_line": 10 },
  "attrs": {}, "resolved": true }
```
Direction convention: **edge points from dependent to dependency** (`A -> B` means "A needs B"). Upstream of X = what X points to; downstream = what points to X.

| kind | source -> target | notes |
|---|---|---|
| `includes` | model -> view/dashboard | the model's includes reach the file that defines it |
| `extends` | view/explore/dashboard -> parent; **also field -> parent field** (and tile -> parent tile) for every inherited or overridden field | `ordinal` = position in `extends: [a,b]` list. Field-level edges make impact propagate: changing a parent field impacts every child copy that does not override it. `attrs.overrides` lists the parameters whose parent value is no longer used; those stop the chain ([diff](diff.md)). A parameter that inserts `${EXTENDED}` still contains the parent's value, so it is not listed. |
| `refines` | *(reserved, not emitted in v0.x)* | Refinements are recorded as `extra_locations` on the refined node, not as edges. |
| `joins` | explore -> its base view; explore -> join node; join node -> view (`from`/name) | `relationship`, `join_type` and `sql_hash` are on the join node |
| `derives_from` | view -> `table` ; pdt -> pdt/view/explore (`explore_source`) ; generated field -> group | `attrs.implicit: true` when the view has no `sql_table_name`, so its own name is the table. `attrs.conditional: true`: only inside a Liquid branch |
| `references` | field/set/view/join/explore -> field/set/view; explore/join -> join; view/explore/model -> datagroup; tile -> explore/join/field/dashboard filter; dashboard filter -> explore/field/dashboard filter | hard dependency, from `${}` in SQL or a parameter that names the target ([LookML rules](lookml-rules.md) §4, §5 and §10). Some never reach the SQL, such as `drill_fields`: `attrs.via` tells them apart. `attrs.via`: those parameters. `attrs.explores`: set when the link does not hold in every explore that uses the view. `attrs.in_sql_comment: true`: the reference is only in a SQL comment. `attrs.excluded: true`: the target is only named to leave it out (`-field`). `attrs.in_query: true`: the query of a tile uses the target |
| `conditional_ref` | field/join/explore/view -> field/view | Liquid references, and `${}` inside a Liquid branch ([LookML rules](lookml-rules.md) §6). Same attrs as `references` |

An edge found in several places keeps the first in `source_location` and the rest in `extra_locations`.

Unresolved targets: `resolved: false`, target = `unresolved:*` node, plus diagnostic.

## 7. Diagnostics
```json
{ "code": "LKML-E001", "severity": "error|warning|info", "file": "x.view.lkml", "line": 12, "message": "..." }
```
Codes defined in [LookML rules](lookml-rules.md).

## 8. Design notes
- Refinements are location metadata, not edges, to keep the graph readable.
- Every field is always a node in the JSON; the UI collapses or filters.
- View and explore ids are model-scoped because Looker only requires their names to be unique [within a model](https://docs.cloud.google.com/looker/docs/reference/param-view-view), and because each model can include different refinements. A view used by two models is therefore two nodes with the same `source_location`. Selectors use `model:name`, or the name alone to match every model ([commands](commands.md)).
- A view or explore that no model includes cannot be used in Looker. It gets no node, and its file is listed as `LKML-I002`.
