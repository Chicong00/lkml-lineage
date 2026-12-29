# LookML Lineage for VS Code

**See what depends on what in your LookML, and what your change affects, without leaving the editor.**

Open source · Works in VS Code and Cursor · Makes no network requests

## What a change affects

The **Changes** tab compares your files with a branch. It lists what you changed, what broke and what is affected. It is updated when you save, so you don't have to commit first.

![The Changes tab: a modified and a deleted field, the broken join, and the affected measure and dashboard tile](https://raw.githubusercontent.com/Chicong00/lkml-lineage/main/docs/images/vscode-changes.png)

## Lineage at your cursor

The **Lineage** tab shows what the model, explore, view, field or dashboard at your cursor uses, and what uses it.

![The Lineage tab: the tables, views, joins and dashboard around the explore orders](https://raw.githubusercontent.com/Chicong00/lkml-lineage/main/docs/images/vscode-lineage.png)

*Both pictures show a made-up bakery project.*

## Get started

1. [Install lkml-lineage](https://github.com/Chicong00/lkml-lineage/blob/main/docs/usage/install.md), the program that reads your project. The extension needs it.
2. Open a `.lkml` or `.dashboard.lookml` file.
3. Click the graph button at the top right, or run **LookML Lineage: Show Lineage** from the Command Palette.

If your project imports other projects, run `lkml-lineage deps` once in its folder.

## In the panel

| To | Do |
|---|---|
| Open the code of an object, and highlight its path | Click it |
| See the lineage of another object | Double-click it, or use the search box |
| See what a link is | Click the arrow |
| See more or less | Choose how many links to follow, next to **Uses** and **Used by** |
| Keep the graph while you move | Turn off **Follow cursor** |
| Put your changes in a pull request | Commit, then click **Copy for pull request** in **Changes** |

## Your code stays on your computer

The extension makes no network requests, and does nothing in a folder that you have not [trusted](https://code.visualstudio.com/docs/editor/workspace-trust). It doesn't run SQL or need access to Looker.

## Learn more

- [Using the extension](https://github.com/Chicong00/lkml-lineage/blob/main/docs/usage/vscode.md)
- [What lkml-lineage covers](https://github.com/Chicong00/lkml-lineage#what-it-covers)
- [Questions and problems](https://github.com/Chicong00/lkml-lineage/issues). They are public, so don't include LookML or names from your company.

lkml-lineage is an independent project, not affiliated with or endorsed by Google or Looker.
