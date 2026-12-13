# Command-Line Guide

This page explains PyDrime's command groups and behavior that is not obvious from
command syntax. The {doc}`cli-reference` is generated from the current Click command
tree and contains the complete command and option reference.

## Global options

Options such as credentials, profile selection, output format, logging, and schema
validation belong to the root command. Put them **before the command or resource
group**. Put command-specific options after the command:

```bash
pydrime --profile backup folder list
pydrime --json file head report.txt
pydrime --api-key "$DRIME_API_KEY" upload ./report.pdf
```

For example, `--json` after `file` is not a root option. Use `pydrime --help` to inspect
global options and `pydrime COMMAND --help` for command-specific help. The exact option
sets are maintained in the {doc}`cli-reference`.

## Command families

| Area                     | Commands                                                                        | Purpose                                                                       |
| ------------------------ | ------------------------------------------------------------------------------- | ----------------------------------------------------------------------------- |
| Setup and account        | `init`, `status`, `whoami`, `notifications`, `usage`                            | Configure credentials and inspect account or storage information              |
| Navigation and discovery | `cd`, `pwd`, `ls`, `du`, `recent`, `starred`, `trash`                           | Navigate and inspect remote entries                                           |
| Transfers                | `upload`, `download`, `sync`, `validate`                                        | Transfer local files and check upload results                                 |
| Entry management         | `mkdir`, `rename`, `mv`, `cp`, `rm`, `restore`, `share`, `update-entry`, `stat` | Create, organize, share, and manage entries                                   |
| File operations          | `file ...`                                                                      | File-specific reading, metadata, duplicate, archive, and integrity operations |
| Folder operations        | `folder ...`                                                                    | Folder listing, paths, counts, and available-name lookup                      |
| Workspace                | `workspace ...`                                                                 | Select and manage workspaces                                                  |
| Local policy             | `auth ...`, `profile ...`, `capabilities`                                       | Inspect credentials and active profile restrictions                           |
| Encrypted storage        | `vault ...`                                                                     | Manage encrypted vault files and synchronization                              |
| Servers                  | `server ...`                                                                    | Run storage protocol services                                                 |

## Credentials and profiles

`pydrime init` prompts for a Drime Cloud token, validates it, and saves it in
`~/.config/pydrime/config`. A token can also be supplied through the root
`--token`/`--api-key` option. Use named profiles to select credentials, a default
workspace, and local policy:

```bash
pydrime auth status
pydrime profile list
pydrime profile show
pydrime profile use backup
pydrime --profile backup status
pydrime capabilities
```

Profile inspection does not reveal credential values. A locked profile pins a workspace
and restricts actions according to its allow/deny policy. It can also pin a root folder.
Use `capabilities` to inspect the active profile's safe capabilities. The root
`--load-dotenv FILE` option is available only with unlocked profiles.

## JSON output

Use root-level `--json` for commands that support structured output. PyDrime's CLI uses
a versioned `pydrime.cli.v1` result envelope; command-specific information is in its
`data` field. Error results retain structured error details. JSON is useful for scripts,
but not every command supports it, and some file-reading commands return
content-specific data such as filenames, lines, or base64-encoded bytes.

JSON is not supported by `vault lock`, `vault unlock`, or the long-running
`server restic`, `server s3`, and `server webdav` commands. Vault unlock and lock write
shell commands to stdout, while servers stream service output.

## Navigation, paths, and workspaces

`cd` changes the current remote folder and saves that folder context for later commands.
`pwd` shows the folder and workspace. With no parent argument, `ls` lists the current
folder. Commands that accept names or relative paths resolve them from the current
folder in the selected workspace; IDs can be used when names are ambiguous.

The configured workspace is used when a command does not specify one. A command's
`--workspace` option can select a workspace for that operation. `workspace use` changes
the configured workspace and resets the current folder to that workspace's root.
Workspace names are matched case-insensitively; duplicate names require an ID. Personal
storage is selected with ID `0` or the name `personal`.

Locked profiles have additional boundaries. They are pinned to a workspace and may
restrict actions or paths. Workspace discovery and selecting another workspace are not
generally available to a locked profile; use its pinned workspace ID.

## Top-level file and folder operations

The top-level commands cover common tasks: `upload` and `download` transfer files,
`sync` reconciles a local directory with remote storage, and `validate` checks that
uploaded paths exist with matching sizes and complete-upload metadata. `mkdir`,
`rename`, `mv`, `cp`, `share`, and `update-entry` organize entries. `ls` provides a
listing, while `du` reports details such as size. Use `trash`, `restore`, and `starred`
for those entry collections.

For command-specific behavior, including path identifiers and options, see the
{doc}`cli-reference`.

## The `file` and `folder` groups

Use `file` for operations that apply specifically to files. Its commands include `cat`,
`head`, and `tail` for text content, plus duplicate management, tags, metadata, archive
extraction, conversion, backup history, and integrity operations. Download binary
content instead of printing it with `file cat`.

`folder` contains folder-specific operations such as listing folders, looking up a
folder path, counting entries, and requesting an available name. Global options still go
before the group:

```bash
pydrime --json file verify-integrity 123 --file ./report.pdf
pydrime --profile backup folder list
```

## Synchronization

A plain directory argument to `sync` uses two-way synchronization. Use `--dry-run` to
preview changes before applying them. Explicit sync pairs use the form
`LOCAL:MODE:REMOTE`:

| Mode                  | Behavior                                               |
| --------------------- | ------------------------------------------------------ |
| `twoWay`              | Mirror changes in both directions                      |
| `sourceToDestination` | Apply local changes to Drime only                      |
| `sourceBackup`        | Upload local changes without deleting remote entries   |
| `destinationToSource` | Apply Drime changes locally only                       |
| `destinationBackup`   | Download remote changes without deleting local entries |

Legacy aliases are accepted, but new configurations should use canonical mode names.
Sync can also read a JSON configuration containing multiple pairs. `.pydrignore` files
exclude paths using gitignore-style patterns, with nested files applying to their
subtrees. Syncing into a vault uses `vault sync` and follows the vault's password and
folder rules.

## Integrity and verification

There are three different operations that should not be confused:

- Upload `--sha256` declares a local digest as metadata. It does **not** prove that
  Drime stored those bytes.
- `file hash-check PATH` searches the selected workspace for a matching declared hash.
  It does not identify which entry has the local file's bytes.
- `file verify-integrity ENTRY_ID` checks the exact remote entry against a local file or
  expected SHA-256 digest. Supply exactly one of `--file` or `--sha256`.

Upload `--verify-integrity` hashes one local file and verifies the exact entry ID
returned by Drime. It applies to a single file, can be combined with `--validate`, and
cannot be combined with `--sha256`. Only a verified result exits successfully; a
mismatch or unverified response exits with status 1. A post-upload verification failure
does not undo or retry the upload, so the remote entry may already exist.

`validate` checks file size and complete-upload metadata. It is not a byte-for-byte
integrity check.

## Encrypted vault

Vault operations encrypt local files before upload and decrypt them on download.
`vault unlock` prompts for the password and prints shell commands that keep it in memory
for the current shell session. Evaluate that output in bash or zsh, or pipe it to
`source` in fish. Use `vault lock` to clear the session password. Do not put vault
passwords in command-line arguments. Because unlock and lock use stdout as a shell
protocol, they do not support `--json`.

## Server commands and optional packages

The `server` group provides Restic REST, S3-compatible, and WebDAV services. These
commands are long-running and do not support `--json`. Install the optional `server`
extra when these integrations are needed. In an editable checkout, run
`uv pip install -e '.[server]'`; it installs `pyrestserver`, `pys3local`, and
`pywebdavserver`. See their package documentation for setup and usage.

## Destructive operations and confirmation

Removal commands move entries to trash by default. `rm --no-trash` permanently deletes
selected entries, and `rm --empty-trash` permanently empties the trash. Duplicate and
workspace deletion are also destructive operations. PyDrime prompts for confirmation
when possible. In non-interactive or quiet use, pass `--yes` to the command that
supports it; it is a command option, not a root-level global option. In JSON mode, a
destructive command without confirmation returns `interaction_required` and does not
perform the deletion.

See the {doc}`cli-reference` for exact command syntax and the full Click-generated
command tree.
