# Install

lkml-lineage needs [Git](https://git-scm.com/downloads) and [uv](https://docs.astral.sh/uv/getting-started/installation/), which installs Python tools. Follow the steps for your system.

## Windows

lkml-lineage has not been tried on Windows yet.

1. Open **PowerShell**.
2. Install Git and uv:
   ```powershell
   winget install --id=Git.Git -e
   winget install --id=astral-sh.uv -e
   ```
3. Close PowerShell and open it again, so that it finds them.
4. Install lkml-lineage:
   ```powershell
   uv tool install "git+https://github.com/Chicong00/lkml-lineage@v0.2.1#subdirectory=packages/lkml-lineage"
   ```
5. Check that it works:
   ```powershell
   lkml-lineage --version
   ```

## macOS

1. Open **Terminal**.
2. Install [Homebrew](https://brew.sh), if you don't have it.
3. Install Git and uv:
   ```sh
   brew install git uv
   ```
4. Install lkml-lineage:
   ```sh
   uv tool install "git+https://github.com/Chicong00/lkml-lineage@v0.2.1#subdirectory=packages/lkml-lineage"
   ```
5. Check that it works:
   ```sh
   lkml-lineage --version
   ```

## Linux

1. Open a terminal.
2. Install Git and curl with your package manager. On Ubuntu and Debian:
   ```sh
   sudo apt update && sudo apt install git curl
   ```
   On Fedora:
   ```sh
   sudo dnf install git curl
   ```
3. Install uv:
   ```sh
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```
4. Close the terminal and open it again, so that it finds uv.
5. Install lkml-lineage:
   ```sh
   uv tool install "git+https://github.com/Chicong00/lkml-lineage@v0.2.1#subdirectory=packages/lkml-lineage"
   ```
6. Check that it works:
   ```sh
   lkml-lineage --version
   ```

## If the command isn't found

Run `uv tool update-shell`, then open a new terminal.

## Update

The install command names a release. To move to a newer one, find it under [releases](https://github.com/Chicong00/lkml-lineage/releases) and run the install command again with its number in place of `v0.2.1`. For the VS Code extension, [install the `.vsix` file](vscode.md#install) of the same release.

## Remove

```sh
uv tool uninstall lkml-lineage
```

Removing it leaves the cache: see [Your data](commands.md#your-data).
