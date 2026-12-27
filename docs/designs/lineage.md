# Lineage in the editor

*Built: the lineage at the cursor, the changes of the branch, and search.*

What the VS Code extension shows for one object, and how it gets it from `lkml-graph`.

## 1. Which object
The innermost object whose code contains the line of the cursor.

- A refinement (`view: +orders`) belongs to the view or explore it refines.
- A timeframe has no code of its own, so the line gives its `dimension_group`.
- An inherited field is not at the line of its parent: that line gives the parent.
- When several objects are on one line, the line does not say which is meant, so it gives the object around them.
- In a model file, a line outside every block gives the model.
- A view is a separate object in each model that includes it. The user chooses the model, and it stays chosen.
- In a dashboard: the tile or filter, else the dashboard.
- A file that no model includes has no lineage, and the panel says so.

## 2. What is shown
| Cursor on | Shown |
|---|---|
| field, set, join, tile, dashboard filter | These, as rows in the box of their view, explore or dashboard |
| view, explore, dashboard, datagroup | Boxes only. The links of rows are joined into their boxes |
| model | Its explores, then what those use |

- **Uses** and **used by** follow the links of the [graph](graph.md) in both directions, two steps by default and one for a model. The user can choose 0 to 3 steps, or all.
- All links between the shown objects are drawn, from what is used (left) to what uses it (right). An arrow passes above or below the boxes on its way, so it can be followed.
- The lineage of a field ends at a view, explore or join: the field does not need everything that they need.
- A link that cannot change a value, such as `drill_fields`, is dotted and not followed further. These are the links that count as *related* in the [diff](diff.md) §3. A conditional link is dashed.
- `includes` is left out, because a model includes every one of its views. So are links that are only in a SQL comment.
- For a field, the explores that use its view are listed below the graph.
- At most 200 objects, the nearest first. The panel says how many there are.
- A view shows how many of its fields are not shown, and can be opened to show them all. Links between its fields and the other shown fields are then drawn too. The timeframes of a `dimension_group` are not counted or added: the group stands for them.

## 3. The panel
- It follows the cursor. A click on an object opens its code and keeps the graph; a double click shows the lineage of that object.
- A click also shows the path of the object: everything it uses and everything that uses it, among what is shown, by the rules of §2. The rest is dimmed. A click on the name of a box does this for all its rows.
- A click on an arrow names both ends and the kinds of link between them.
- Boxes can be dragged. They stay there until another object is chosen or **Reset layout** is clicked.
- It is updated when a file is saved, created or deleted, also by Git. While a file has unsaved changes its lines can differ from the saved file, so the panel keeps the graph and asks to save.
- A file that cannot be read, for example because a `}` is missing, keeps its last readable version, so that its fields do not look deleted. The panel names the file.
- The mark of an object and its arrows have the color of their kind, never of a direction or a change. What happened to an object on this branch is written as a word. When several links are joined into one arrow, it has the color of the first of `extends`, `derives_from`, `joins`, `references`, `contains`. An arrow to something that is not found is always red.
- The name of a field is shown before its type: when there is no room for both, the type is cut or left out. The tooltip has both.
- A view, PDT, explore and dashboard have no mark and are not in the legend: their title says the kind, in its color.
- A legend explains the other colors and the arrows that are in the current graph. The user can close it.

- 🔑 is a dimension with `primary_key: yes`. It is always the first row of its box. The other rows are below the rows they use.
- Search finds objects whose name, view and kind contain every word. The best match of the name comes first, own objects before inherited ones.

### Changes
A second tab shows the [diff](diff.md) of the branch, by the same rules and with the same counts as `lkml-graph diff`.

- It compares the files on disk with the commit where the branch left the chosen branch. The first choice is the default branch of `origin` that Git knows, else `main`, else `master`. If none exists, the user has to choose. The panel always names the branch, and remembers the choice for the folder.
- It shows what is changed, broken and affected in one model, with the links between them. The user can choose another model. The counts are for all models.
- A broken link is drawn from the deleted object, or from the name that is not found. Also when it only displays something, which the graph of the pull request leaves out.
- A deleted object has no code to open. Its tooltip says where it was.
- The same words are shown in the lineage, and the tab has the number of changes.
- **Copy for pull request** puts the [text for a pull request](diff.md#5-pull-request-text) on the clipboard. It covers commits only, so the panel names LookML files with changes that are not committed.
- It is updated with the lineage, and after a commit or a change of branch.

## 4. Protocol
The extension starts `lkml-graph serve --stdio` once for each window. They exchange JSON-RPC 2.0 messages with the `Content-Length` headers of the [Language Server Protocol](https://microsoft.github.io/language-server-protocol/). Messages for people go to stderr.

| Method | Parameters | Result |
|---|---|---|
| `initialize` | `protocol: 1` | `protocol`, `engine_version`. Another protocol number is an error |
| `graph/at` | `file` (full path), `line` (from 1) | `ids` (one for each model), `message`, `unreadable` (files), `version` |
| `graph/lineage` | `id`, `up`, `down` (`null`: no limit), `open` (ids of views to show all fields of, may be left out) | `focus`, `level`, `nodes`, `arrows`, `explores`, `total`, `version` |
| `graph/changes` | `file`, `base` (branch, or `null`), `model` (id, or `null`) | `base`, `branches`, `message`, `commit`, `changed` (number), `summary`, `model`, `models`, `nodes`, `arrows`, `explores`, `total`, `statuses` (a word for each object of every model), `problems`, `unreadable`, `version` |
| `graph/pullRequest` | `file`, `base` | `text` (Markdown), `uncommitted` (files) |
| `graph/search` | `file`, `text` | `found` (12 at most), `total` |
| `workspace/filesChanged` | | None, it is a notification. The project is read again with the next question |
| `shutdown` | | `null`, and the program ends. It also ends when its input is closed |

- `graph/at` finds the project of the file, like the [commands](commands.md) do. A file of an imported project stays in the project that imports it.
- `hidden` of a node is the number of fields of a view that are not shown.
- A problem with the base, such as a branch that does not exist, is the `message` of `graph/changes` and not an error, so that the user can choose another one. The rest is then left out.
- `version` changes when the project was read again.
- Errors: `-32601` unknown method, `-32602` wrong parameters, `-32603` internal, `1001` the project cannot be loaded. The text is shown to the user. Problems in the LookML are never errors.

## 5. The extension
- Plain JavaScript without packages or a build step, so what is in the repository is what runs.
- It finds `lkml-graph` with the setting `lkmlGraph.enginePath`, else on the `PATH`, else in `~/.local/bin`, where uv installs it. When a copy does not start, for example an old one in a Python environment, it tries the next one. A project cannot change this setting.
- It does nothing in a folder that the user does not [trust](https://code.visualstudio.com/docs/editor/workspace-trust), and makes no network requests.
- When `lkml-graph` stops, the panel says so and offers to restart it. It does not restart by itself.
