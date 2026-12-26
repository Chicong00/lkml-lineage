# VS Code

The extension shows the lineage of the model, explore, view or field at your cursor.

## Install

1. [Install lkml-graph](install.md).
2. The extension is not in the Marketplace yet. To try it, clone the repo and start VS Code with it:

```sh
git clone https://github.com/Chicong00/LookML-Lineage-CLI
code --extensionDevelopmentPath="$PWD/LookML-Lineage-CLI/packages/vscode" <folder of your LookML project>
```

The first path is the folder of the extension, the second your LookML project. You can run it from any folder if both are full paths.

3. If your project imports other projects, run `lkml-graph deps` once in its folder: see [imported projects](commands.md#imported-projects).

## See the lineage

1. Open a `.lkml` file and click the graph button at the top right, or run **LookML Lineage: Show Lineage**.
2. Put the cursor on a model, explore, view or field.

| You see | Meaning |
|---|---|
| Blue mark, left | What the object uses |
| Orange mark, right | What uses the object |
| Solid arrow | From what is used to what uses it |
| Dashed arrow | Conditional: through Liquid |
| Dotted arrow | Cannot change a value, such as `drill_fields` |
| `↳` | Inherited with `extends` |
| Red | Not found |

| To | Do |
|---|---|
| Open the code of an object | Click it |
| See the lineage of another object | Double-click it, or put the cursor on it |
| See more or less | Choose how many links to follow, next to **Uses** and **Used by** |
| Keep the graph while you move | Turn off **Follow cursor** |
| See another model | Choose it in **Model**, shown when several models include the file |
| Move and zoom | Drag, scroll, or click **Fit** |

The lineage is updated when you save.
