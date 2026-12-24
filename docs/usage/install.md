# Install

You need [Git](https://git-scm.com/downloads) and [uv](https://docs.astral.sh/uv/getting-started/installation/), which installs Python tools.

## 1. Install uv

On **Windows** (not tried yet):

```powershell
winget install --id=astral-sh.uv -e
```

On **macOS**:

```sh
brew install uv
```

Then open a new terminal.

## 2. Install lkml-graph

The command downloads it from GitHub:

```sh
uv tool install "git+https://github.com/Chicong00/LookML-Lineage-CLI#subdirectory=packages/lkml-graph"
```

Check that it works:

```sh
lkml-graph --version
```

If the command isn't found, run `uv tool update-shell` and open a new terminal.

## Update or remove

```sh
uv tool upgrade lkml-graph
uv tool uninstall lkml-graph
```

Removing it leaves the cache: see [Your data](commands.md#your-data).
