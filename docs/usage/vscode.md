# VS Code

The extension shows the lineage of the model, explore, view, field or dashboard at your cursor.

## Install

The extension works in VS Code and Cursor. It is not in the Marketplace yet, so searching there does not find it: you install it from a file.

1. [Install lkml-lineage](install.md).
2. Download `lkml-lineage-0.2.1.vsix` from the [release page](https://github.com/Chicong00/lkml-lineage/releases/tag/v0.2.1).
3. In VS Code or Cursor, open the Command Palette (**Ctrl+Shift+P**, on macOS **Cmd+Shift+P**) and run **Extensions: Install from VSIX...**.
4. Choose the file you downloaded.
5. If your project imports other projects, run `lkml-lineage deps` once in its folder: see [imported projects](commands.md#imported-projects).

If you installed the extension when it was called `lkml-graph`, uninstall that one.

## See the lineage

1. Open a `.lkml` or `.dashboard.lookml` file and click the graph button at the top right, or run **LookML Lineage: Show Lineage**.
2. Put the cursor on a model, explore, view, field, or a tile of a dashboard.

| You see | Meaning |
|---|---|
| Outlined object | The lineage is of this one. The line of your cursor picks the innermost object around it |
| Left of it, right of it | What it uses, what uses it |
| Color | The kind of object or link: see the legend in the panel |
| Arrow | From what is used to what uses it |
| Dashed arrow | Conditional: through Liquid |
| Dotted arrow | Cannot change a value, such as `drill_fields` |
| 🔑 | Primary key |
| `Σ` | Measure, with its type |
| Gray name | A field that is only shown because you opened its view |
| `↳` | Inherited with `extends` |
| Red | Not found |

| To | Do |
|---|---|
| Open the code of an object, and highlight its path | Click it. Click the background to end the highlight |
| See what a link is | Click the arrow: both ends and the kinds of link are named below the graph |
| See the other fields of a view | Click **+12 more** |
| See the lineage of another object | Double-click it, put the cursor on it, or find it with the search box |
| See more or less | Choose how many links to follow, next to **Uses** and **Used by** |
| Keep the graph while you move | Turn off **Follow cursor** |
| See another model | Choose it in **Model**, shown when several models include the file |
| Move and zoom | Drag the background, scroll, or click **Fit** |
| Move a box | Drag it. **Reset layout** puts all boxes back |

The lineage is updated when you save. With a folder open, it is also updated when another program changes a file in it, such as `git switch`. For a file outside the open folders, or with no folder open, only saving in VS Code updates it: after other changes, run **LookML Lineage: Restart**. It follows two links in each direction, one for a model, and shows at most 200 objects, the nearest first. The extension makes no network requests, and does nothing in a folder that you have not [trusted](https://code.visualstudio.com/docs/editor/workspace-trust).

## See what your changes affect

Click **Changes**. It compares your files with the branch in **Compared with**, and is updated when you save. You do not have to commit first.

| Word | Meaning |
|---|---|
| `added`, `modified`, `deleted` | You changed it. The tooltip names the changed parameters |
| `broken` | It uses something that does not exist, or something that is broken |
| `affected` | It uses something you changed |
| `conditional` | The same, but only through Liquid or a join that not every query uses |

Click an object to see how the change gets there. The same words are shown in the lineage. A change of only a label or a description is not listed, because nothing depends on it.

To put the changes in a pull request, commit them, click **Copy for pull request** and paste the text in its description on GitHub. [`lkml-lineage diff`](commands.md) writes the same text.
