[![PyPI - Version](https://img.shields.io/pypi/v/pydrime)](https://pypi.org/project/pydrime/)
![PyPI - Python Version](https://img.shields.io/pypi/pyversions/pydrime)
![PyPI - Downloads](https://img.shields.io/pypi/dm/pydrime)
[![codecov](https://codecov.io/gh/nixwerk/pydrime/graph/badge.svg?token=iCHXwbjAXG)](https://codecov.io/gh/nixwerk/pydrime)

# PyDrime

A command-line tool for uploading files and directories to Drime Cloud. This library was
influenced by the great
[filen.io cli tool](https://github.com/FilenCloudDienste/filen-cli) and it's
[sync lib](https://github.com/FilenCloudDienste/filen-sync).

## ⚠️ Disclaimer

**PyDrime is an unofficial, community-developed library and is not affiliated with,
endorsed by, or supported by Drime or the Drime Cloud service.**

This software is provided "as is", without warranty of any kind, express or implied,
including but not limited to the warranties of merchantability, fitness for a particular
purpose and noninfringement. In no event shall the authors or copyright holders be
liable for any claim, damages or other liability, whether in an action of contract, tort
or otherwise, arising from, out of or in connection with the software or the use or
other dealings in the software.

**Use at your own risk.** The authors are not responsible for any data loss, corruption,
or other issues that may arise from using this tool. Always maintain backups of your
important data.

## Features

- Upload individual files or entire directories
- Download files and folders by name, ID, or hash
- **Sync** local directories with Drime Cloud (bidirectional and one-way modes)
- **Encrypted Vault** for secure file storage with client-side encryption
- Recursive directory scanning
- Progress tracking with visual feedback
- Dry-run mode to preview uploads
- Parallel uploads/downloads with configurable workers
- Duplicate file detection and removal
- Support for environment-based configuration
- Rich terminal output with colors
- JSON output for scripting and automation

## Installation

### Requirements

PyDrime requires Python 3.10 or newer and syncengine `>=0.4.0,<0.5`. The package manager
installs syncengine as a PyDrime dependency.

### From source

```bash
# Clone the repository
git clone https://github.com/nixwerk/pydrime.git
cd pydrime

# Install in editable development mode
uv pip install -e .

# Or install with development dependencies
uv pip install -e ".[dev]"

```

### Termux specific install instruction

```bash
pkg install -y rust binutils
```

### From pypi

```bash
pip install pydrime
```

## Configuration

Before using the tool, you need to configure your Drime Cloud API credentials.

### Recommended: Use `pydrime init` Command

The easiest way to configure your API key:

```bash
pydrime init
```

This will:

1. Prompt you for your API key
2. Validate the key with Drime Cloud
3. Store it securely in `~/.config/pydrime/config`
4. Set appropriate file permissions (owner read/write only)

### Alternative Configuration Methods

#### Option 1: Environment Variable

```bash
export DRIME_API_KEY="your_api_key_here"
```

#### Option 2: .env File

Create a `.env` file in your project directory:

```bash
cp .env.example .env
# Edit .env and add your API key
```

#### Option 3: Command-line Argument

Pass the API key directly when running commands:

```bash
pydrime upload /path/to/file --api-key "your_api_key_here"
```

### Configuration Priority

The tool checks for API keys in the following order (highest to lowest priority):

1. Command-line `--api-key` argument
2. `DRIME_API_KEY` environment variable
3. `~/.config/pydrime/config` file
4. Local `.env` file

## Usage

### Initial Setup

Configure your API key (first time only):

```bash
pydrime init
```

### Check Connection Status

Verify your API key and connection:

```bash
pydrime status
```

### Upload a File

```bash
pydrime upload /path/to/file.txt
```

### Upload to Specific Workspace

```bash
pydrime upload /path/to/file.txt --workspace 123
```

### Upload a Directory

```bash
pydrime upload /path/to/directory
```

### Specify Remote Path

```bash
pydrime upload /path/to/file.txt --remote-path "folder/file.txt"
```

### Dry Run (Preview)

```bash
pydrime upload /path/to/directory --dry-run
```

### Progress Tracking

PyDrime provides real-time progress tracking during uploads with three modes:

**Rich Interactive Progress (default):**

```bash
pydrime upload /path/to/folder
```

Shows an animated progress bar with file names, transfer speed, and ETA.

**Simple Text Progress (CI/CD friendly):**

```bash
pydrime upload /path/to/folder --simple-progress
```

Outputs clean line-by-line progress suitable for logs and CI/CD pipelines.

**No Progress (silent mode):**

```bash
pydrime upload /path/to/folder --no-progress
```

Disables all progress output for automated scripts.

### Parallel Uploads

Upload multiple files simultaneously for faster transfers:

```bash
pydrime upload /path/to/folder -j 10
```

The `-j` flag controls the number of parallel uploads (default: 1).

### Duplicate File Handling

Control how duplicate files are handled during upload:

**Skip duplicates:**

```bash
pydrime upload /path/to/folder --on-duplicate skip
```

**Rename duplicates:**

```bash
pydrime upload /path/to/folder --on-duplicate rename
```

Automatically renames files like `file.txt` → `file (1).txt`.

**Replace duplicates:**

```bash
pydrime upload /path/to/folder --on-duplicate replace
```

Replaces existing files with the new version (old files moved to trash).

**Ask for each duplicate (default):**

```bash
pydrime upload /path/to/folder --on-duplicate ask
```

Prompts for each duplicate file individually.

### List Remote Files

List files in root:

```bash
pydrime ls
```

List files in a specific folder (by ID):

```bash
pydrime ls 12345
```

Search for files:

```bash
pydrime ls --query "report"
```

### Create Remote Directory

Create folder in root:

```bash
pydrime mkdir "My Folder"
```

Create folder in a specific parent (by ID):

```bash
pydrime mkdir "Subfolder" --parent-id 12345
```

### Download Files

Download a single file:

```bash
pydrime download abc123hash
```

Download multiple files:

```bash
pydrime download hash1 hash2 hash3
```

Download to specific location:

```bash
pydrime download abc123hash --output /path/to/save/file.txt
```

### Rename Files

Rename by ID:

```bash
pydrime rename 12345 "New File Name.txt"
```

Rename by name (in current directory):

```bash
pydrime rename "oldname.txt" "newname.txt"
```

Rename with description:

```bash
pydrime rename 12345 "New Name" --description "Updated file"
```

### Delete Files

Move to trash by ID:

```bash
pydrime rm 12345
```

Delete by name (in current directory):

```bash
pydrime rm test.txt
```

Delete folder by name:

```bash
pydrime rm drime_test
```

Delete multiple files (mix IDs and names):

```bash
pydrime rm 12345 test.txt folder_name
```

Delete permanently (cannot be undone):

```bash
pydrime rm 12345 --no-trash
```

### Share Files

Create a shareable link by ID:

```bash
pydrime share 12345
```

Share by name (in current directory):

```bash
pydrime share test.txt
```

Create password-protected link:

```bash
pydrime share 12345 --password "mypassword"
```

Create link with expiration:

```bash
pydrime share 12345 --expires "2025-12-31T23:59:59.000000Z"
```

Create link allowing edits:

```bash
pydrime share 12345 --allow-edit --allow-download
```

### Workspace Management

Show the configured workspace, list accessible workspaces, and select one by ID or name:

```bash
pydrime workspace
pydrime workspace list
pydrime workspace use Research
pydrime workspace show Research
pydrime workspace create "Research"
pydrime workspace rename Research "Research Team"
pydrime workspace avatar Research ./avatar.png
pydrime workspace stats Research
pydrime workspace roles
pydrime workspace delete Research
```

Workspace names match without case sensitivity. If names are duplicated, use an ID. The
`personal` alias and ID `0` select personal storage for `use`, `show`, and `stats`.
Changing the selected workspace resets the current folder to its root. Deleting the
active team workspace returns the CLI to personal storage and its root folder. Rename,
delete, and avatar operations do not apply to personal storage. Deletion prompts for
confirmation; `--yes` is required in non-interactive use.

Use these commands to inspect the authenticated user and page through notifications:

```bash
pydrime whoami
pydrime notifications --per-page 20 --page 1
```

### Folder Operations

```bash
pydrime folder list
pydrime folder list --workspace 5
pydrime folder count 456
pydrime folder path FOLDER_HASH
```

### File Operations

```bash
pydrime file cat readme.txt
pydrime file head report.txt
pydrime file tail report.txt
pydrime file metadata 123 --last-modified 1760000000000
pydrime file metadata 123 --exif-json '{"camera": "Example"}' --live-photo-cid CID
pydrime file hash-check ./report.pdf
pydrime file verify-integrity 123 --file ./report.pdf
pydrime file verify-integrity 123 --sha256 SHA256_HEX
pydrime file extract 321 --parent 0 --password
pydrime file tags report
pydrime file backups 123
pydrime file convert --url SOURCE_URL --filename report.docx --format pdf
pydrime file duplicates
```

### File and Folder Operations

```bash
pydrime update-entry 123 --name "report.pdf" --description "Quarterly report"
pydrime ls
pydrime stat report.pdf
pydrime mv report.pdf 456
pydrime cp report.pdf 789
pydrime restore 123 124
pydrime folder available-name "report.pdf" --parent 456 --workspace 123
pydrime rm some-entry
```

Global options stay before the resource group, for example
`pydrime --json file head report.txt` or `pydrime --json folder count 456`.

`--json` is rejected for `vault lock` and `vault unlock`, which write shell commands to
stdout, and for long-running `server restic`, `server s3`, and `server webdav`
processes. These commands reject JSON mode rather than mixing shell or server protocol
output with a JSON document.

For `mv`, the final argument is the destination folder. `cp` accepts an optional final
destination folder. `hash-check` computes a SHA-256 digest from a local file, and
`verify-integrity` accepts either a local file or a digest. The `extract --password`
option prompts with hidden input. Do not put archive passwords in command-line
arguments. Destructive `rm` and workspace deletion prompt for confirmation; use `--yes`
for non-interactive operation. Use `pydrime rm --empty-trash --yes` to permanently empty
the trash.

Integrity values have different meanings:

| Value or operation                  | Meaning                                                                                              |
| ----------------------------------- | ---------------------------------------------------------------------------------------------------- |
| `FileEntry.hash`                    | Opaque Drime provider identifier used for downloads, not a content digest.                           |
| `FileEntry.file_hash`               | Declared SHA-256 metadata. It may be client supplied and does not prove server verification.         |
| `pydrime file hash-check`           | Workspace-wide lookup for matching declared hash metadata, not proof about a specific entry's bytes. |
| `pydrime file verify-integrity`     | Exact-entry server check against the expected SHA-256.                                               |
| `pydrime upload --verify-integrity` | Uploads without declared `fileHash`, then verifies the exact returned entry.                         |
| Upload `verify_upload`              | Checks upload-response completeness/metadata (currently size and users), not stored-byte integrity.  |

`verify-integrity` exits 0 for `VERIFIED` and 1 for both `MISMATCH` and `UNVERIFIED`.
The sync adapter maps the opaque `hash` to syncengine's `download_id`, but does not
advertise `file_hash` as a content-hash capability because provenance cannot be
guaranteed for arbitrary entries. Default sync comparison therefore falls back to
size/mtime where needed.

Ordinary `pydrime sync` also skips generating `file_hash` metadata by default. The
explicit `pydrime upload --sha256` option remains available for clients that need to
declare a local digest, but that declaration is not proof of the bytes Drime stored.

### Verified Upload and rclone Integrity

Use `--verify-integrity` to hash a single local file once, upload without predeclared
`fileHash` metadata, and verify the exact entry ID returned by Drime:

```bash
pydrime upload ./report.pdf --verify-integrity
```

This mode exits 0 only when verification succeeds and, when requested, `--validate` also
passes. Mismatch, unverified results, malformed upload responses, and post-upload
verification API failures exit 1. It can be combined with `--validate` but not with
`--sha256`. The latter remains available to explicitly declare a client-computed digest,
which is not proof of the bytes Drime stored. If verification fails after upload, the
entry remains on Drime. For mismatch, unverified results, or post-upload API failures,
the command reports the entry ID and local SHA-256 when available, without automatic
deletion or retry.

#### Current rclone behavior

As of 2026-12-13, the [published rclone Drime documentation](https://rclone.org/drime/)
says modification times and hashes are unsupported. Default sync therefore compares file
sizes, not content. The
[rclone SHA-256 and modification-time PR #10116](https://github.com/rclone/rclone/pull/10116)
remains unreleased; do not assume `rclone --checksum` provides Drime SHA-256 support
until it lands in a release and that release advertises the hash capability. The
upstream review discussion also cautions against duplicating rclone core's post-transfer
comparison and cleanup inside the backend.

When Drime-specific entry IDs and integrity semantics matter, prefer the native rclone
`drime` backend over the PyDrime S3 compatibility server. Until native hash support is
released, `rclone check --download` compares the actual bytes by downloading both sides:

```bash
rclone check /local/path drime:remote/path --download
```

For an exact Drime entry ID, PyDrime can verify a known local file directly:

```bash
pydrime file verify-integrity ENTRY_ID --file /local/path/file
```

#### Large objects and future provider support

Server-side hashing can be slow for multi-gigabyte objects and may exceed Drime's
reported roughly 120-second gateway timeout. A timeout can leave the uploaded object
without a usable server hash. Treat the result as unverified or as a post-upload
verification error, not as a match, and use the preserved entry ID to reconcile it.

Trusted hashes for old or externally uploaded entries require an explicit Drime
contract, such as a dedicated server-hash endpoint, an unambiguous compute-hash
operation, or verified-hash provenance in file-entry responses. Do not send a fabricated
all-zero digest to trigger hash computation. Until that contract exists, PyDrime keeps
syncengine's `content_hash` capability disabled.

### Sync Files

Synchronize local directory with Drime Cloud:

```bash
# Default two-way sync
pydrime sync ./my_folder

# Sync with specific remote path
pydrime sync ./docs -r remote_docs

# Preview sync changes (dry run)
pydrime sync ./data --dry-run

# Using sync modes explicitly (format: local:mode:remote)
pydrime sync /home/user/docs:twoWay:/Documents
pydrime sync ./backup:sourceBackup:/Backup
```

**Canonical Sync Modes:**

- `twoWay` - Mirror changes in both directions
- `sourceToDestination` - Apply local changes to Drime only
- `sourceBackup` - Upload local changes without deleting remote entries
- `destinationToSource` - Apply Drime changes locally only
- `destinationBackup` - Download remote changes without deleting local entries

Pydrime also accepts these legacy aliases:

- `tw` for `twoWay`
- `std` and `localToCloud` for `sourceToDestination`
- `sb` and `localBackup` for `sourceBackup`
- `dts` and `cloudToLocal` for `destinationToSource`
- `db` and `cloudBackup` for `destinationBackup`

Use canonical names in new sync configurations.

**Ignore Files (.pydrignore):**

You can exclude files from sync and upload operations by creating `.pydrignore` files.
These work like `.gitignore` files with support for gitignore-style patterns:

```bash
# Example .pydrignore file
*.log           # Ignore all .log files
node_modules/   # Ignore node_modules directory
!important.log  # But keep important.log
/build          # Ignore build only at root
**/cache/**     # Ignore cache directories anywhere
```

`.pydrignore` files are hierarchical - rules in subdirectories can override parent
rules.

### Find Duplicates

Find and optionally delete duplicate files:

```bash
# Show duplicates (dry run)
pydrime file duplicates

# Find in specific folder recursively
pydrime file duplicates --folder "My Documents" --recursive

# Actually delete duplicates (moves to trash)
pydrime --yes file duplicates --delete
```

Deletion is interactive by default. When prompting is unavailable or `--quiet` is used,
include global `--yes`. In JSON mode, deletion without `--yes` returns an
`interaction_required` result and does not delete anything. To delete and return
structured output, use `pydrime --json --yes file duplicates --delete`.

### Storage Usage

Check storage for the configured workspace, or select one explicitly:

```bash
pydrime usage
pydrime usage --workspace 123
```

Drime reports used and remaining space. PyDrime calculates total capacity as
`used + available` and shows the percentage used.

### Vault Commands

The vault provides encrypted file storage with client-side encryption:

VaultConfig adoption and credential migration are deferred to a separate follow-up. This
release keeps the existing vault configuration behavior.

```bash
# Show vault information
pydrime vault show

# Unlock vault for current session
eval $(pydrime vault unlock)

# List vault files
pydrime vault ls
pydrime vault ls MyFolder

# Upload file to vault (will prompt for password)
pydrime vault upload secret.txt
pydrime vault upload document.pdf -f MyFolder

# Download file from vault
pydrime vault download secret.txt
pydrime vault download secret.txt -o decrypted.txt

# Delete vault file
pydrime vault rm secret.txt

# Lock vault (clear password from session)
eval $(pydrime vault lock)
```

## Server Features

### Restic Server Mode

PyDrime can run a restic REST server backed by Drime Cloud storage, allowing you to use
restic for backups without managing local storage. This feature uses your existing
pydrime credentials automatically.

#### Installation

```bash
pip install pydrime[server]
```

#### Quick Start

```bash
# Start server (uses your pydrime credentials)
pydrime server restic

# Server runs on http://localhost:8000
# Now use restic with this URL:
restic -r rest:http://localhost:8000/mybackup init
restic -r rest:http://localhost:8000/mybackup backup ~/Documents
```

#### Command Options

- `--listen :PORT`: Change server port (default: 8000)
- `--workspace ID`: Use specific workspace (default: your pydrime default)
- `--htpasswd-file FILE`: Enable authentication with htpasswd file
- `--append-only`: Prevent deletions (safer for backups)
- `--tls`: Enable HTTPS (requires --tls-cert and --tls-key)
- `--debug`: Show detailed logs
- `--no-verify-upload`: Disable upload verification (not recommended)

#### Examples

```bash
# Start on custom port
pydrime server restic --listen :9000

# Use specific workspace
pydrime server restic --workspace 1593

# Enable authentication
pydrime server restic --htpasswd-file ~/.htpasswd

# Append-only mode (recommended for production)
pydrime server restic --append-only

# HTTPS mode
pydrime server restic --tls --tls-cert cert.pem --tls-key key.pem
```

#### Security Notes

- Authentication is **disabled by default** for convenience
- For production use, enable authentication with `--htpasswd-file`
- Consider using `--append-only` to prevent accidental deletions
- Use `--tls` for encrypted connections

#### Integration with Restic

Once the server is running:

```bash
# Initialize repository
restic -r rest:http://localhost:8000/myrepo init

# Create backup
restic -r rest:http://localhost:8000/myrepo backup ~/data

# List snapshots
restic -r rest:http://localhost:8000/myrepo snapshots

# Restore
restic -r rest:http://localhost:8000/myrepo restore latest --target ~/restore
```

### S3 Server Mode

Run an S3-compatible server backed by Drime Cloud storage. This allows you to access
your Drime files using any S3-compatible client (AWS CLI, rclone, s3cmd, etc.).

#### Installation

```bash
pip install pydrime[server]
```

This installs both `pyrestserver` and `pys3local` packages needed for server
functionality.

#### Quick Start

```bash
# Start S3 server (no authentication by default)
pydrime server s3

# Start on custom port
pydrime server s3 --listen :9001

# Enable authentication with custom credentials
pydrime server s3 --access-key-id mykey --secret-access-key mysecret --no-auth=false

# Limit access to specific folder
pydrime server s3 --root-folder /backup

# Use specific workspace
pydrime server s3 --workspace 123
```

#### Command Options

- `--listen TEXT`: Listen address (default: `:9000`)
- `--access-key-id TEXT`: AWS access key ID (default: `minioadmin`)
- `--secret-access-key TEXT`: AWS secret access key (default: `minioadmin`)
- `--region TEXT`: AWS region name (default: `us-east-1`)
- `--no-auth`: Disable authentication (default: enabled)
- `--workspace INTEGER`: Workspace ID (uses pydrime default if not specified)
- `--root-folder TEXT`: Root folder path to limit S3 access scope
- `--debug`: Enable debug logging

#### Security Notes

- **Authentication is DISABLED by default** for convenience
- To enable authentication, remove the `--no-auth` flag and set custom credentials
- When authentication is enabled, clients must use the configured access key and secret
- Always use authentication for production deployments or public-facing servers

#### Using with S3 Clients

**AWS CLI:**

```bash
# Without authentication (default)
aws s3 ls --endpoint-url http://localhost:9000 --no-sign-request
aws s3 cp file.txt s3://mybucket/ --endpoint-url http://localhost:9000 --no-sign-request

# With authentication
aws configure set aws_access_key_id minioadmin
aws configure set aws_secret_access_key minioadmin
aws s3 ls --endpoint-url http://localhost:9000
```

**rclone:**

```bash
# Without authentication
rclone lsd s3server: --s3-endpoint http://localhost:9000 --s3-no-check-bucket

# With authentication - add to rclone config
[s3server]
type = s3
provider = Other
endpoint = http://localhost:9000
access_key_id = minioadmin
secret_access_key = minioadmin
```

**s3cmd:**

```bash
# Configure s3cmd
s3cmd --configure

# Use with custom endpoint
s3cmd --host=localhost:9000 --host-bucket=localhost:9000 ls
```

#### Integration Example

```bash
# Start S3 server in background
pydrime server s3 &

# Upload files via AWS CLI
aws s3 cp myfile.txt s3://mybucket/ --endpoint-url http://localhost:9000 --no-sign-request

# Sync directory with rclone
rclone sync /local/path s3server:mybucket --s3-endpoint http://localhost:9000

# Use as backup target
aws s3 sync /data s3://backup/ --endpoint-url http://localhost:9000
```

### WebDAV Server Mode

Run a WebDAV server backed by Drime Cloud storage. This allows you to mount your Drime
files as a network drive on Windows, macOS, or Linux.

#### Installation

```bash
pip install pydrime[server]
```

This installs the `pywebdavserver` package along with `pyrestserver` and `pys3local`
needed for full server functionality.

#### Quick Start

```bash
# Start WebDAV server (no authentication by default)
pydrime server webdav

# Start on custom port
pydrime server webdav --port 9090

# Enable authentication
pydrime server webdav --username myuser --password mypass --no-auth=false

# Start in read-only mode
pydrime server webdav --readonly

# Use specific workspace
pydrime server webdav --workspace 123

# Enable HTTPS
pydrime server webdav --ssl-cert cert.pem --ssl-key key.pem
```

#### Command Options

- `--host TEXT`: Host address to bind to (default: `0.0.0.0`)
- `--port INTEGER`: Port number to listen on (default: `8080`)
- `--username TEXT`: WebDAV username for authentication
- `--password TEXT`: WebDAV password for authentication
- `--no-auth`: Disable authentication (default: enabled)
- `--readonly`: Enable read-only mode (no writes allowed)
- `--workspace INTEGER`: Workspace ID (uses pydrime default if not specified)
- `--cache-ttl FLOAT`: Cache TTL in seconds for Drime backend (default: `300.0`)
- `--max-file-size INTEGER`: Maximum file size in bytes (default: 5GB)
- `--ssl-cert PATH`: Path to SSL certificate file (for HTTPS)
- `--ssl-key PATH`: Path to SSL private key file (for HTTPS)
- `--verbose`: Increase verbosity (-v, -vv, -vvv)

#### Security Notes

- **Authentication is DISABLED by default** for convenience
- To enable authentication, provide both `--username` and `--password`
- When authentication is enabled, clients must provide credentials when mounting
- Always use authentication for production deployments or public-facing servers
- Consider using HTTPS with `--ssl-cert` and `--ssl-key` for encrypted connections

#### Mounting WebDAV Share

**Windows:**

1. Open File Explorer
2. Right-click "This PC" → "Map network drive"
3. Enter URL: `http://localhost:8080`
4. If authentication enabled, provide username and password

Or using command line:

```cmd
net use Z: http://localhost:8080
```

**macOS:**

1. Open Finder
2. Go → Connect to Server (⌘K)
3. Enter URL: `http://localhost:8080`
4. Click "Connect"

Or using command line:

```bash
# Mount to /Volumes/DrimeDrive
mkdir -p ~/DrimeDrive
mount_webdav -S http://localhost:8080 ~/DrimeDrive
```

**Linux (GNOME/Nautilus):**

```bash
# Using Nautilus file manager
nautilus http://localhost:8080

# Or mount with davfs2
sudo apt install davfs2
sudo mount -t davfs http://localhost:8080 /mnt/drime
```

**Linux (KDE/Dolphin):**

1. Open Dolphin
2. Network → Add Network Folder
3. Select "WebDAV" and enter URL: `http://localhost:8080`

#### Using with Command-Line Tools

**cadaver (WebDAV command-line client):**

```bash
# Install cadaver
sudo apt install cadaver  # Debian/Ubuntu
brew install cadaver      # macOS

# Connect to server
cadaver http://localhost:8080

# Commands inside cadaver
ls              # List files
get file.txt    # Download file
put local.txt   # Upload file
```

**curl:**

```bash
# List files
curl http://localhost:8080/

# Download file
curl http://localhost:8080/file.txt -o file.txt

# Upload file
curl -T myfile.txt http://localhost:8080/myfile.txt

# With authentication
curl -u myuser:mypass http://localhost:8080/
```

#### Integration Example

```bash
# Start WebDAV server with authentication
pydrime server webdav --username admin --password secret --no-auth=false &

# Mount on Linux
sudo mount -t davfs -o username=admin,password=secret http://localhost:8080 /mnt/drime

# Copy files to mounted drive
cp -r /local/data/* /mnt/drime/

# Access from any WebDAV-compatible application
# (e.g., office suites, media players, backup tools)
```

#### Standalone WebDAV Server

For more advanced configuration options, you can use pywebdavserver directly:

```bash
pip install pywebdavserver
pywebdavserver serve --backend-config drime-personal
```

See the
[pywebdavserver documentation](https://github.com/nixwerk/pydrime/tree/main/pywebdavserver)
for more information.

### Standalone REST Server

Use pyrestserver directly for more configuration options:

```bash
pip install pyrestserver
pyrestserver serve
```

See the
[pyrestserver documentation](https://github.com/nixwerk/pydrime/tree/main/pyrestserver)
for more information.

## Command Reference

### init

Initialize Drime Cloud configuration.

```bash
pydrime init [OPTIONS]
```

**Options:**

- `-k, --api-key TEXT`: Drime Cloud API key (will prompt if not provided)

**Description:** Stores your API key securely in `~/.config/pydrime/config` for future
use. The command validates the API key before saving.

### status

Check API key validity and connection status.

```bash
pydrime status [OPTIONS]
```

**Options:**

- `-k, --api-key TEXT`: Drime Cloud API key

**Description:** Verifies that your API key is valid and displays information about the
logged-in user.

### upload

Upload a file or directory to Drime Cloud.

```bash
pydrime upload [OPTIONS] PATH
```

**Arguments:**

- `PATH`: Local file or directory to upload

**Options:**

- `-r, --remote-path TEXT`: Remote destination path with folder structure (e.g.,
  "/folder1/folder2/file.txt")
- `-w, --workspace INTEGER`: Workspace ID (uses the configured default when omitted)
- `-k, --api-key TEXT`: Drime Cloud API key
- `--dry-run`: Show what would be uploaded without actually uploading
- `-j, --workers INTEGER`: Number of parallel upload workers (default: 1)
- `-c, --chunk-size INTEGER`: Multipart chunk size in MB (default: 25MB, range: 5-100MB)
- `-m, --multipart-threshold INTEGER`: File size threshold in MB for multipart upload
  (default: 30MB, minimum: 1MB)
- `--simple-progress`: Use simple text progress display (CI/CD friendly)
- `--no-progress`: Disable progress display
- `--on-duplicate [ask|replace|rename|skip]`: How to handle duplicates (default: ask)

**Description:** Uploads files to Drime Cloud with real-time progress tracking. It
automatically chooses between simple and multipart uploads. Files larger than the 30MB
default threshold use multipart upload; files at or below it use simple upload.
Interrupted multipart uploads can resume when retried with the same unchanged file,
destination, workspace, credentials, and chunk size. Session state is saved under
`~/.config/pydrime/multipart`. Supports parallel uploads for faster transfers and
flexible duplicate handling.

### ls

List files in a Drime Cloud directory.

```bash
pydrime ls [OPTIONS] [PARENT_ID]
```

**Arguments:**

- `PARENT_ID`: ID of parent folder (omit to list root files)

**Options:**

- `-q, --query TEXT`: Search query to filter files by name
- `-k, --api-key TEXT`: Drime Cloud API key

**Description:** Lists files and displays them in a formatted table showing ID, name,
type, and size.

### mkdir

Create a directory in Drime Cloud.

```bash
pydrime mkdir [OPTIONS] NAME
```

**Arguments:**

- `NAME`: Name of the directory to create

**Options:**

- `-p, --parent-id INTEGER`: Parent folder ID (omit to create in root)
- `-k, --api-key TEXT`: Drime Cloud API key

### download

Download file(s) from Drime Cloud by hash.

```bash
pydrime download [OPTIONS] HASH_VALUES...
```

**Arguments:**

- `HASH_VALUES`: One or more file hashes to download

**Options:**

- `-o, --output TEXT`: Output file path (for single file only)
- `-k, --api-key TEXT`: Drime Cloud API key

**Description:** Downloads files from Drime Cloud using their hash values. Can download
multiple files at once.

### rename

Rename a file or folder entry.

```bash
pydrime rename [OPTIONS] ENTRY_IDENTIFIER NEW_NAME
```

**Arguments:**

- `ENTRY_IDENTIFIER`: ID or name of the entry to rename (names are resolved in the
  current working directory)
- `NEW_NAME`: New name for the entry

**Options:**

- `-d, --description TEXT`: New description for the entry
- `-k, --api-key TEXT`: Drime Cloud API key

**Examples:**

```bash
pydrime rename 12345 "newfile.txt"         # Rename by ID
pydrime rename test.txt "newfile.txt"      # Rename by name
pydrime rename drime_test my_folder        # Rename folder by name
pydrime rename test.txt file.txt -d "Desc" # Rename with description
```

### rm

Delete one or more file or folder entries.

```bash
pydrime rm [OPTIONS] [ENTRY_IDENTIFIERS]...
```

**Arguments:**

- `ENTRY_IDENTIFIERS`: One or more entry IDs or names to delete. Omit them when using
  `--empty-trash`. Names are resolved in the current working directory.

**Options:**

- `--no-trash`: Delete specified entries permanently (cannot be undone)
- `--empty-trash`: Permanently delete all trashed entries
- `-y, --yes`: Skip confirmation (required for non-interactive use)
- `-w, --workspace INTEGER`: Workspace ID (uses configured default if omitted)
- `-k, --api-key TEXT`: Drime Cloud API key

**Description:** Moves entries to trash by default. `--no-trash` permanently deletes
selected entries, while `--empty-trash` permanently removes all trashed entries.
Destructive operations prompt for confirmation. Use `--yes` for non-interactive
operation.

**Examples:**

```bash
pydrime rm 480424796                    # Delete by ID
pydrime rm test1.txt                    # Delete by name
pydrime rm drime_test                   # Delete folder by name
pydrime rm test1.txt test2.txt          # Delete multiple files
pydrime rm 480424796 drime_test         # Mix IDs and names
pydrime rm --no-trash test1.txt        # Permanent deletion
pydrime rm --empty-trash --yes             # Permanently empty the trash
```

### share

Create a shareable link for a file or folder.

```bash
pydrime share [OPTIONS] ENTRY_IDENTIFIER
```

**Arguments:**

- `ENTRY_IDENTIFIER`: ID or name of the entry to share (names are resolved in the
  current working directory)

**Options:**

- `-p, --password TEXT`: Optional password for the link
- `-e, --expires TEXT`: Expiration date (format: 2025-12-31T23:59:59.000000Z)
- `--allow-edit`: Allow editing through the link
- `--allow-download`: Allow downloading through the link (default: True)
- `-k, --api-key TEXT`: Drime Cloud API key

**Description:** Creates a public shareable link for a file or folder with optional
password protection and expiration.

**Examples:**

```bash
pydrime share 480424796                   # Share by ID
pydrime share test1.txt                   # Share by name
pydrime share drime_test                  # Share folder by name
pydrime share test.txt -p mypass123       # Share with password
pydrime share test.txt -e 2025-12-31      # Share with expiration
pydrime share test.txt --allow-edit       # Allow editing
```

## Development

### Setup Development Environment

```bash
# Install with development dependencies
uv pip install -e ".[dev]"

# Run tests
pytest

# Format code
ruff format .

# Lint code
ruff check .
```

## API Integration Notes

PyDrime follows the current Drime API contracts. See the
[Python API reference](docs/api.md), [CLI behavior guide](docs/cli.md), and
[generated CLI reference](docs/cli-reference.md) for exact command syntax.

## Troubleshooting

### "API key not configured" Error

Make sure you've set the `DRIME_API_KEY` environment variable or created a `.env` file
with your API key.

### Permission Denied Errors

If you encounter permission errors when scanning directories, the tool will skip those
files and continue with accessible ones.

### API Connection Issues

Verify that:

1. Your API key is valid
2. You have internet connectivity
3. The Drime Cloud API is accessible (not behind a firewall)

## License

MIT License - see LICENSE file for details
