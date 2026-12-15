# Quick Start

This guide walks through common PyDrime workflows. For every command option and
additional example, see the {doc}`cli-reference`. For installation instructions, see
{doc}`installation`.

## Configure credentials and profiles

Initialize the local configuration and follow the prompts to provide and validate your
Drime Cloud API key:

```bash
pydrime init
```

You can also provide credentials through the `DRIME_API_KEY` environment variable, the
`~/.config/pydrime/config` file, a local `.env` file, or a command-line option. The
credential lookup order is `--api-key`, `DRIME_API_KEY`, the PyDrime config file, then
`.env`:

```bash
export DRIME_API_KEY="your_api_key_here"
pydrime status
```

The `--api-key` option is also available as `--token`. Prefer an environment variable or
configured credential to avoid putting a secret in shell history.

Named profiles let you select profile-specific credentials, workspace, and policy.
Inspect and switch the configured profile, or select one for a single command:

```bash
pydrime profile list
pydrime profile show
pydrime profile use work
pydrime --profile work status
```

See the {doc}`cli-reference` for creating profiles and their policy options.

## Check the connection

Check whether the configured credentials work and inspect the authenticated user:

```bash
pydrime status
pydrime whoami
```

## Upload files

Upload a file or a directory. Directory uploads include their contents recursively. Use
`--workspace` to target a workspace and `--remote-path` to choose a remote location:

```bash
pydrime upload ./report.pdf
pydrime upload ./project --workspace 123
pydrime upload ./project --remote-path "Archives/Project"
```

Use `--on-duplicate skip` for incremental uploads. `--validate` checks uploaded file
sizes and metadata. To verify the exact uploaded entry against its local SHA-256 digest,
use `--verify-integrity` or the explicit integrity command below. For CI logs,
`--simple-progress` prints text updates, and `--no-progress` disables progress output.
See the {doc}`cli-reference` for parallel uploads, ignore files, and other upload
options.

## Find and download files

List files in the current folder, navigate to a folder by ID or name, or search by
query:

```bash
pydrime ls
pydrime ls 12345
pydrime ls Documents
pydrime ls --query "report"
```

Download by name, path, hash, or numeric ID. Folder downloads include their contents,
and multiple entries can be downloaded in one command:

```bash
pydrime download report.pdf
pydrime download Documents/report.pdf
pydrime download 480424796
pydrime download file1.txt file2.txt
pydrime download Documents --output ./downloads
```

Downloads overwrite existing local files by default. Choose `--on-duplicate skip` to
preserve them or `--on-duplicate rename` to keep both versions.

## Organize files

Create folders, navigate the remote tree, and print the current location:

```bash
pydrime mkdir "Research"
pydrime cd "Research"
pydrime pwd
pydrime cd ..
```

Rename entries by ID or name. Remove or share an entry as needed:

```bash
pydrime rename 12345 "Final report.pdf"
pydrime rm 12345
pydrime share 12345
```

Destructive commands prompt for confirmation by default. For non-interactive use, pass
`--yes` to commands that provide that option. Share links can also be protected with a
password or expiration. See the {doc}`cli-reference` for details.

## Synchronize local and remote files

A directory sync uses two-way mode by default. Preview changes with `--dry-run` before
applying a sync:

```bash
pydrime sync ./documents --dry-run
pydrime sync ./documents
```

Use an explicit sync pair to choose a mode and remote path. `twoWay` mirrors changes in
both directions. `sourceToDestination` applies local changes remotely, while
`sourceBackup` uploads local changes without deleting remote entries:

```bash
pydrime sync ./documents:twoWay:/Documents
pydrime sync ./backup:sourceBackup:/Backup
```

Canonical modes are `twoWay`, `sourceToDestination`, `sourceBackup`,
`destinationToSource`, and `destinationBackup`. Legacy abbreviations are accepted, but
use canonical names in new configurations. Sync and upload honor hierarchical
`.pydrignore` files. See the {doc}`cli-reference` for JSON configurations and all sync
options.

## Validate uploads and verify integrity

Validate uploaded paths and check the command's exit status in scripts:

```bash
pydrime validate ./documents
pydrime validate uploaded_files && echo "All files validated successfully"
```

For exact content verification, compare a remote entry with its local file or a known
SHA-256 digest:

```bash
pydrime file verify-integrity 123 --file ./report.pdf
pydrime file verify-integrity 123 --sha256 "$EXPECTED_SHA256"
```

Find duplicates without deleting anything first. Deletion requires explicit confirmation
in non-interactive use; in JSON mode, provide `--yes` or the command returns
`interaction_required` without deleting files:

```bash
pydrime file duplicates
pydrime file duplicates --folder "Documents" --recursive
pydrime file duplicates --delete --yes
```

## Check storage and account activity

Check used and available storage for the configured workspace, or select a workspace
explicitly. You can also page through account notifications:

```bash
pydrime usage
pydrime usage --workspace 123
pydrime notifications --per-page 20 --page 1
```

## Manage workspaces

List available workspaces, inspect one, and select the active workspace by ID or name:

```bash
pydrime workspace list
pydrime workspace show Research
pydrime workspace use Research
```

Names are matched case-insensitively. Use an ID when names are ambiguous. Switching
workspaces resets the current folder to root. `0` and `personal` select personal
storage. Deleting the active team workspace returns the CLI to personal storage and
root. Personal storage cannot be renamed, deleted, or assigned an avatar. Workspace
deletion requires confirmation, and non-interactive use requires `--yes`.

Workspace administration commands include create, rename, avatar upload, statistics,
role listing, and deletion:

```bash
pydrime workspace create "Research"
pydrime workspace rename Research "Research Team"
pydrime workspace avatar "Research Team" ./avatar.png
pydrime workspace stats "Research Team"
pydrime workspace roles
pydrime workspace delete "Research Team"
```

## Use the encrypted vault

Vault commands encrypt files before uploading and decrypt them when downloading. Unlock
the vault for the current shell session, then inspect it or transfer files:

```bash
# bash or zsh
eval "$(pydrime vault unlock)"
pydrime vault show
pydrime vault ls
pydrime vault upload ./secrets
pydrime vault download report.pdf
pydrime vault lock
```

For fish, use `pydrime vault unlock | source`. The password is prompted for and held in
memory for the shell session. Do not pass vault passwords as command-line values. Vault
unlock and lock use a shell-output protocol and do not support `--json`. See the
{doc}`cli-reference` for vault sync and folder options.

## Update entries and extract archives

Update an entry's name or description, request an available name in a folder, or extract
an archive to a destination folder:

```bash
pydrime update-entry 123 --name "report.pdf" --description "Quarterly report"
pydrime folder available-name "report.pdf" --parent 456 --workspace 123
pydrime file extract 321 --parent 0 --password
```

The archive password option prompts using hidden input. Do not put archive passwords on
the command line.

## Optional server integrations

WebDAV and restic server integrations are distributed separately from PyDrime:

```bash
uv pip install pywebdavserver pyrestserver
```

See the packages' documentation for setup and usage.

## Use the Python API

Create a client, upload a file, list entries, and download a file:

```python
from pathlib import Path

from pydrime import DrimeClient

client = DrimeClient(api_key="your_api_key_here")

result = client.upload_file(Path("report.pdf"))
print(f"Uploaded: {result}")

files = client.list_files()
for file in files.get("data", []):
    print(f"{file['name']} - {file['type']}")

saved_path = client.download_file("abc123hash")
print(f"Downloaded to: {saved_path}")
```

## Handle errors

Catch specific exceptions before the common `DrimeAPIError` base class:

```python
from pathlib import Path

from pydrime import (
    DrimeAPIError,
    DrimeAuthenticationError,
    DrimeClient,
)

try:
    client = DrimeClient(api_key="your_api_key_here")
    client.upload_file(Path("report.pdf"))
except DrimeAuthenticationError:
    print("Invalid API key")
except DrimeAPIError as error:
    print(f"API error: {error}")
```

See {doc}`api` for the Python API and {doc}`exceptions` for the full exception hierarchy
and handling guidance.
