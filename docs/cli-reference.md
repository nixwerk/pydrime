# CLI option reference

> Generated from the Click command tree. Do not edit by hand.

## `pydrime`

```text
Usage: pydrime [OPTIONS] COMMAND [ARGS]...

  PyDrime - Upload and download files with profile-aware local policy.

Options:
  -k, --token, --api-key TEXT     Personal access token (legacy --api-key alias
                                  supported)
  --profile TEXT                  Named execution profile
  --load-dotenv FILE              Explicitly load credentials from a dotenv file
                                  (unlocked profiles only)
  -q, --quiet                     Suppress non-essential output
  --json                          Output in JSON format
  --validate-schema               Enable API schema validation warnings (for debugging)
  --log-level [error|warning|info|debug|api]
                                  Log level (enables logging to console, or file if
                                  --log-file is set)
  --log-file PATH                 Log to file instead of console (default:
                                  ~/.config/pydrime/logs/pydrime.log)
  --version                       Show the version and exit.
  --help                          Show this message and exit.

Commands:
  auth           Inspect local token configuration.
  capabilities   Show command requirements and the active profile's safe capabilities.
  cd             Change current working directory (folder).
  cp             Duplicate entries, optionally specifying a final destination folder.
  download       Download file(s) or folder(s) from Drime Cloud.
  du             Show disk usage information for files and folders.
  file           File-specific Drime operations.
  folder         Folder-specific Drime operations.
  index          Build and inspect the local, non-authoritative Drime inventory.
  init           Initialize Drime Cloud configuration.
  ls             List files and folders in a Drime Cloud directory.
  mcp            Run the read-only MCP server over stdio.
  mkdir          Create a directory in Drime Cloud.
  mv             Move entries to a destination folder.
  notifications  List a page of notifications.
  operations     Discover registered PyDrime operations.
  profile        Inspect and manage named execution profiles.
  pwd            Print current working directory and workspace.
  recent         List recently accessed files.
  rename         Rename a file or folder entry.
  restore        Restore entries from the trash.
  rm             Delete or trash file and folder entries.
  server         Start storage servers using Drime Cloud credentials.
  share          Create a shareable link for file(s) or folder(s).
  starred        List starred files and folders.
  stat           Show detailed statistics for a file or folder.
  status         Check API key validity and connection status.
  sync           Sync files between local directory and Drime Cloud.
  trash          List deleted files and folders in trash.
  update-entry   Update a file or folder entry by ID or name.
  upload         Upload a file or directory to Drime Cloud.
  usage          Display storage space usage information.
  validate       Validate that local files/folders are uploaded with correct size.
  vault          Manage encrypted vault storage.
  whoami         Show the authenticated Drime user.
  workspace      Manage Drime workspaces.
```

## `pydrime auth`

```text
Usage: pydrime auth [OPTIONS] COMMAND [ARGS]...

  Inspect local token configuration.

Options:
  --help  Show this message and exit.

Commands:
  status  Show token configuration without exposing credentials.
```

## `pydrime auth status`

```text
Usage: pydrime auth status [OPTIONS]

  Show token configuration without exposing credentials.

Options:
  --help  Show this message and exit.
```

## `pydrime capabilities`

```text
Usage: pydrime capabilities [OPTIONS]

  Show command requirements and the active profile's safe capabilities.

Options:
  --help  Show this message and exit.
```

## `pydrime cd`

```text
Usage: pydrime cd [OPTIONS] [FOLDER_IDENTIFIER]

  Change current working directory (folder).

  FOLDER_IDENTIFIER: ID or name of the folder to navigate to                    (omit or
  use 0 or / for root, use .. for parent)

  Examples:     pydrime cd 480432024    # Navigate to folder with ID 480432024
  pydrime cd ..           # Navigate to parent folder     pydrime cd "My Folder"  #
  Navigate to folder named "My Folder"     pydrime cd              # Navigate to root
  directory     pydrime cd 0            # Navigate to root directory     pydrime cd /
  # Navigate to root directory

Options:
  --help  Show this message and exit.
```

## `pydrime cp`

```text
Usage: pydrime cp [OPTIONS] ITEMS...

  Duplicate entries, optionally specifying a final destination folder.

Options:
  --workspace INTEGER  Workspace ID
  --help               Show this message and exit.
```

## `pydrime download`

```text
Usage: pydrime download [OPTIONS] ENTRY_IDENTIFIERS...

  Download file(s) or folder(s) from Drime Cloud.

  ENTRY_IDENTIFIERS: One or more file/folder paths, names, glob patterns,
  hashes, or numeric IDs

  Supports file/folder paths (e.g., folder/file.txt), names (resolved in current
  directory), glob patterns (*, ?, []), numeric IDs, and hashes. Folders are
  automatically downloaded recursively with all their contents using the sync engine for
  reliable downloads.

  Glob patterns:     * matches any sequence of characters     ? matches any single
  character     [abc] matches any character in the set

  Examples:     pydrime download folder/file.txt              # Download by path
  pydrime download a/b/c/file.txt               # Download from nested path     pydrime
  download 480424796                    # Download file by ID     pydrime download
  NDgwNDI0Nzk2fA               # Download file by hash     pydrime download test1.txt
  # Download file by name     pydrime download test_folder                  # Download
  folder (uses sync)     pydrime download 480424796 480424802          # Multiple files
  by ID     pydrime download -o ./dest test_folder        # Download to dir     pydrime
  download test_folder --on-duplicate skip    # Skip existing     pydrime download
  "*.txt"                      # Download all .txt files     pydrime download "bench*"
  # Entries starting with "bench"     pydrime download "file?.txt"                  #
  Match file1.txt, file2.txt

Options:
  -o, --output TEXT               Output directory path (for folders or multiple files)
  -d, --on-duplicate [skip|overwrite|rename]
                                  Action when file exists locally (default: overwrite)
  -j, --workers INTEGER           Number of parallel workers (default: 1, use 4-8 for
                                  parallel downloads)
  --no-progress                   Disable progress bars
  --simple-progress               Use simple text progress (no spinners/animations,
                                  suitable for CI/CD or piped output)
  --help                          Show this message and exit.
```

## `pydrime du`

```text
Usage: pydrime du [OPTIONS] [PARENT_IDENTIFIER]

  Show disk usage information for files and folders.

  PARENT_IDENTIFIER: ID or name of parent folder (omit to show current directory)

  Similar to Unix du command, shows detailed information about files and folders
  including size, type, and metadata. Folder sizes already include all files inside. Use
  'ls' command for simple file listing.

  Examples:     pydrime du                  # Show current directory info     pydrime du
  480432024        # Show folder by ID     pydrime du test_folder      # Show folder by
  name     pydrime du Documents        # Show folder by name

Options:
  -d, --deleted                   Show deleted files
  -s, --starred                   Show starred files
  -r, --recent                    Show recent files
  -S, --shared                    Show shared files
  -p, --page TEXT                 Display files in specified folder hash/page
  -w, --workspace INTEGER         Workspace ID
  -q, --query TEXT                Search by name
  -t, --type [folder|image|text|audio|video|pdf]
                                  Filter by file type
  --help                          Show this message and exit.
```

## `pydrime file`

```text
Usage: pydrime file [OPTIONS] COMMAND [ARGS]...

  File-specific Drime operations.

Options:
  --help  Show this message and exit.

Commands:
  backups           Show backup history for a file.
  cat               Print file contents to standard output.
  convert           Convert a remote file to another format.
  duplicates        Find and optionally delete duplicate files.
  extract           Extract an archive into a folder, prompting securely when needed.
  hash-check        Check whether a local file's SHA-256 hash exists in Drime.
  head              Print first lines of a file.
  metadata          Set file modification time, EXIF data, or Live Photo metadata.
  tags              List file tags, optionally filtered by query text.
  tail              Print last lines of a file.
  verify-integrity  Verify a remote entry using a local file or SHA-256 digest.
```

## `pydrime file backups`

```text
Usage: pydrime file backups [OPTIONS] FILE_ID

  Show backup history for a file.

Options:
  --workspace INTEGER  Workspace ID
  --help               Show this message and exit.
```

## `pydrime file cat`

```text
Usage: pydrime file cat [OPTIONS] IDENTIFIER

  Print file contents to standard output.

  IDENTIFIER: File path, name, hash, or numeric ID

  Displays the entire contents of a cloud file. For binary files, use the download
  command instead.

  Examples:

      pydrime file cat readme.txt              # By name
      pydrime file cat folder/config.json      # By path
      pydrime file cat 480424796               # By numeric ID
      pydrime file cat NDgwNDI0Nzk2fA          # By hash
      pydrime file cat readme.txt -n           # With line numbers

Options:
  -n, --number  Number all output lines
  --help        Show this message and exit.
```

## `pydrime file convert`

```text
Usage: pydrime file convert [OPTIONS]

  Convert a remote file to another format.

Options:
  --url TEXT           Source file URL  [required]
  --filename TEXT      Original filename  [required]
  --format TEXT        Requested output format  [required]
  --workspace INTEGER  Workspace ID
  --help               Show this message and exit.
```

## `pydrime file duplicates`

```text
Usage: pydrime file duplicates [OPTIONS]

  Find and optionally delete duplicate files.

  Duplicates are files with the same name but different IDs within the same folder. This
  detects files that were uploaded multiple times with the same name. By default, the
  oldest file (lowest ID) is kept and newer duplicates are deleted.

  Examples:

      # Show duplicates in current folder     pydrime file duplicates

      # Find duplicates in a specific folder by ID     pydrime file duplicates --folder
      12345

      # Find duplicates in a specific folder by name     pydrime file duplicates
      --folder "My Documents"

      # Find duplicates recursively     pydrime file duplicates --recursive

      # Actually delete duplicates (moves to trash)     pydrime file duplicates --delete

      # Keep newest file instead of oldest     pydrime file duplicates --delete --keep-
      newest

Options:
  -w, --workspace INTEGER  Workspace ID (0 for personal workspace)
  -f, --folder TEXT        Folder ID or name to scan (omit for root folder)
  -r, --recursive          Scan recursively into subfolders
  --delete                 Actually delete duplicate files (moves to trash)
  -y, --yes                Confirm duplicate deletion without prompting
  --keep-newest            Keep newest file instead of oldest (default: keep oldest)
  --help                   Show this message and exit.
```

## `pydrime file extract`

```text
Usage: pydrime file extract [OPTIONS] ENTRY_ID

  Extract an archive into a folder, prompting securely when needed.

Options:
  --parent INTEGER     Destination folder ID; use 0 for root  [required]
  --workspace INTEGER  Workspace ID
  --password           Prompt for an archive password without placing it in shell
                       history
  --help               Show this message and exit.
```

## `pydrime file hash-check`

```text
Usage: pydrime file hash-check [OPTIONS] PATH

  Check whether a local file's SHA-256 hash exists in Drime.

Options:
  --workspace INTEGER  Workspace ID
  --help               Show this message and exit.
```

## `pydrime file head`

```text
Usage: pydrime file head [OPTIONS] IDENTIFIER

  Print first lines of a file.

  IDENTIFIER: File path, name, hash, or numeric ID

  Displays the first N lines (default: 10) or bytes of a cloud file.

  Examples:

      pydrime file head readme.txt             # First 10 lines
      pydrime file head readme.txt -n 20       # First 20 lines
      pydrime file head config.json -c 100     # First 100 bytes
      pydrime file head folder/file.txt        # By path

Options:
  -n, --lines INTEGER  Number of lines to show (default: 10)
  -c, --bytes INTEGER  Number of bytes to show (overrides -n)
  --help               Show this message and exit.
```

## `pydrime file metadata`

```text
Usage: pydrime file metadata [OPTIONS] ENTRY_ID

  Set file modification time, EXIF data, or Live Photo metadata.

Options:
  --last-modified INTEGER  Original modification time in epoch ms
  --exif-json TEXT         EXIF metadata as a JSON object
  --live-photo-cid TEXT    Live Photo content identifier
  --help                   Show this message and exit.
```

## `pydrime file tags`

```text
Usage: pydrime file tags [OPTIONS] [QUERY]

  List file tags, optionally filtered by query text.

Options:
  --help  Show this message and exit.
```

## `pydrime file tail`

```text
Usage: pydrime file tail [OPTIONS] IDENTIFIER

  Print last lines of a file.

  IDENTIFIER: File path, name, hash, or numeric ID

  Displays the last N lines (default: 10) or bytes of a cloud file.

  Examples:

      pydrime file tail readme.txt             # Last 10 lines
      pydrime file tail readme.txt -n 20       # Last 20 lines
      pydrime file tail logfile.log -c 500     # Last 500 bytes
      pydrime file tail folder/file.txt        # By path

Options:
  -n, --lines INTEGER  Number of lines to show (default: 10)
  -c, --bytes INTEGER  Number of bytes to show (overrides -n)
  --help               Show this message and exit.
```

## `pydrime file verify-integrity`

```text
Usage: pydrime file verify-integrity [OPTIONS] ENTRY_ID

  Verify a remote entry using a local file or SHA-256 digest.

Options:
  --file FILE
  --sha256 TEXT  Expected SHA-256 digest
  --help         Show this message and exit.
```

## `pydrime folder`

```text
Usage: pydrime folder [OPTIONS] COMMAND [ARGS]...

  Folder-specific Drime operations.

Options:
  --help  Show this message and exit.

Commands:
  available-name  Get an available name in a folder and workspace.
  count           Show the number of entries in a folder.
  list            List all folders in a workspace.
  path            Show a folder path by its opaque Drime hash.
```

## `pydrime folder available-name`

```text
Usage: pydrime folder available-name [OPTIONS] NAME

  Get an available name in a folder and workspace.

Options:
  --parent INTEGER     Parent folder ID
  --workspace INTEGER  Workspace ID
  --help               Show this message and exit.
```

## `pydrime folder count`

```text
Usage: pydrime folder count [OPTIONS] FOLDER_ID

  Show the number of entries in a folder.

Options:
  --help  Show this message and exit.
```

## `pydrime folder list`

```text
Usage: pydrime folder list [OPTIONS]

  List all folders in a workspace.

Options:
  -w, --workspace INTEGER  Workspace ID (defaults to the configured workspace)
  --help                   Show this message and exit.
```

## `pydrime folder path`

```text
Usage: pydrime folder path [OPTIONS] FOLDER_HASH

  Show a folder path by its opaque Drime hash.

Options:
  --help  Show this message and exit.
```

## `pydrime index`

```text
Usage: pydrime index [OPTIONS] COMMAND [ARGS]...

  Build and inspect the local, non-authoritative Drime inventory.

Options:
  --help  Show this message and exit.

Commands:
  build    Create or rebuild a complete local inventory generation.
  diff     Compare the two latest complete local generations without applying changes.
  export   Export the latest complete local inventory generation.
  refresh  Refresh the inventory, publishing only after a complete remote traversal.
  search   Search cached entry names and relative paths with a SQLite GLOB pattern.
  status   Show complete inventory generations without contacting Drime.
```

## `pydrime index build`

```text
Usage: pydrime index build [OPTIONS]

  Create or rebuild a complete local inventory generation.

Options:
  --workspace INTEGER RANGE  [x>=0]
  --database FILE            SQLite database path (defaults to the private PyDrime
                             cache).
  --help                     Show this message and exit.
```

## `pydrime index diff`

```text
Usage: pydrime index diff [OPTIONS]

  Compare the two latest complete local generations without applying changes.

Options:
  --account-id TEXT          Select one cached account namespace.
  --workspace INTEGER RANGE  [x>=0]
  --database FILE            SQLite database path (defaults to the private PyDrime
                             cache).
  --help                     Show this message and exit.
```

## `pydrime index export`

```text
Usage: pydrime index export [OPTIONS]

  Export the latest complete local inventory generation.

Options:
  --json                     Emit the full snapshot as JSON.
  --account-id TEXT          Select one cached account namespace.
  --workspace INTEGER RANGE  [x>=0]
  --output FILE              Write the JSON snapshot to this path.
  --database FILE            SQLite database path (defaults to the private PyDrime
                             cache).
  --help                     Show this message and exit.
```

## `pydrime index refresh`

```text
Usage: pydrime index refresh [OPTIONS]

  Refresh the inventory, publishing only after a complete remote traversal.

Options:
  --workspace INTEGER RANGE  [x>=0]
  --database FILE            SQLite database path (defaults to the private PyDrime
                             cache).
  --help                     Show this message and exit.
```

## `pydrime index search`

```text
Usage: pydrime index search [OPTIONS] PATTERN

  Search cached entry names and relative paths with a SQLite GLOB pattern.

Options:
  --account-id TEXT          Select one cached account namespace.
  --workspace INTEGER RANGE  [x>=0]
  --limit INTEGER RANGE      [1<=x<=1000]
  --database FILE            SQLite database path (defaults to the private PyDrime
                             cache).
  --help                     Show this message and exit.
```

## `pydrime index status`

```text
Usage: pydrime index status [OPTIONS]

  Show complete inventory generations without contacting Drime.

Options:
  --account-id TEXT          Limit status to one cached account.
  --workspace INTEGER RANGE  [x>=0]
  --database FILE            SQLite database path (defaults to the private PyDrime
                             cache).
  --help                     Show this message and exit.
```

## `pydrime init`

```text
Usage: pydrime init [OPTIONS]

  Initialize Drime Cloud configuration.

  Stores your API token in ~/.config/pydrime/config for future use.

Options:
  -k, --token, --api-key TEXT  Personal access token (legacy --api-key alias supported)
  --help                       Show this message and exit.
```

## `pydrime ls`

```text
Usage: pydrime ls [OPTIONS] [PARENT_IDENTIFIER]

  List files and folders in a Drime Cloud directory.

  PARENT_IDENTIFIER: ID, name, or glob pattern of parent folder                    (omit
  to list current directory)

  Supports glob patterns (*, ?, []) to filter entries by name: - * matches any sequence
  of characters - ? matches any single character - [abc] matches any character in the
  set

  Similar to Unix ls command, shows file and folder names in a columnar format. Use 'du'
  command for detailed disk usage information.

  Examples:     pydrime ls                          # List current directory     pydrime
  ls 480432024                # List folder by ID     pydrime ls test_folder
  # List folder by name     pydrime ls Documents                # List folder by name
  pydrime ls "*.txt"                  # List all .txt files     pydrime ls "bench*"
  # List entries starting with bench     pydrime ls "file?.txt"              # Match
  file1.txt, file2.txt, etc.     pydrime ls --page 2 --page-size 100 # List page 2 with
  100 items per page

Options:
  -d, --deleted                   Show deleted files
  -s, --starred                   Show starred files
  -r, --recent                    Show recent files
  -S, --shared                    Show shared files
  --folder-hash TEXT              Display files in specified folder hash/page
  -w, --workspace INTEGER         Workspace ID
  -q, --query TEXT                Search by name
  -t, --type [folder|image|text|audio|video|pdf]
                                  Filter by file type
  --recursive                     List files recursively
  -p, --page INTEGER              Page number (1-based)
  --page-size INTEGER             Number of items per page (default: 50)
  --help                          Show this message and exit.
```

## `pydrime mcp`

```text
Usage: pydrime mcp [OPTIONS]

  Run the read-only MCP server over stdio.

Options:
  --help  Show this message and exit.
```

## `pydrime mkdir`

```text
Usage: pydrime mkdir [OPTIONS] NAME

  Create a directory in Drime Cloud.

  NAME: Name of the directory to create

Options:
  -p, --parent-id INTEGER  Parent folder ID (omit for root)
  --help                   Show this message and exit.
```

## `pydrime mv`

```text
Usage: pydrime mv [OPTIONS] ITEMS...

  Move entries to a destination folder. Use 0 for the workspace root.

Options:
  --workspace INTEGER  Workspace ID
  --help               Show this message and exit.
```

## `pydrime notifications`

```text
Usage: pydrime notifications [OPTIONS]

  List a page of notifications.

Options:
  --per-page INTEGER RANGE  Number of notifications per page  [default: 10; x>=1]
  --page INTEGER RANGE      [default: 1; x>=1]
  --help                    Show this message and exit.
```

## `pydrime operations`

```text
Usage: pydrime operations [OPTIONS] COMMAND [ARGS]...

  Discover registered PyDrime operations.

Options:
  --help  Show this message and exit.

Commands:
  list  List registered operations in stable ID order.
  show  Show metadata for one stable operation ID.
```

## `pydrime operations list`

```text
Usage: pydrime operations list [OPTIONS]

  List registered operations in stable ID order.

Options:
  --help  Show this message and exit.
```

## `pydrime operations show`

```text
Usage: pydrime operations show [OPTIONS] OPERATION_ID

  Show metadata for one stable operation ID.

Options:
  --help  Show this message and exit.
```

## `pydrime profile`

```text
Usage: pydrime profile [OPTIONS] COMMAND [ARGS]...

  Inspect and manage named execution profiles.

Options:
  --help  Show this message and exit.

Commands:
  create  Create a locked profile with a pinned workspace and explicit actions.
  list    List available profile names and the active default.
  show    Show active profile metadata without credential values.
  use     Set the profile used when --profile is not supplied.
```

## `pydrime profile create`

```text
Usage: pydrime profile create [OPTIONS] NAME

  Create a locked profile with a pinned workspace and explicit actions.

Options:
  --workspace INTEGER    Pinned workspace ID  [required]
  --root-folder INTEGER  Optional contained root folder ID
  --credential TEXT      config:default or env:VARIABLE_NAME
  --allow TEXT           Comma-separated policy actions
  --deny TEXT            Comma-separated policy actions to deny
  --activate             Make this the default and active profile
  --help                 Show this message and exit.
```

## `pydrime profile list`

```text
Usage: pydrime profile list [OPTIONS]

  List available profile names and the active default.

Options:
  --help  Show this message and exit.
```

## `pydrime profile show`

```text
Usage: pydrime profile show [OPTIONS]

  Show active profile metadata without credential values.

Options:
  --help  Show this message and exit.
```

## `pydrime profile use`

```text
Usage: pydrime profile use [OPTIONS] NAME

  Set the profile used when --profile is not supplied.

Options:
  --help  Show this message and exit.
```

## `pydrime pwd`

```text
Usage: pydrime pwd [OPTIONS]

  Print current working directory and workspace.

  Shows the current folder ID, name, and default workspace.

  Examples:     pydrime pwd             # Show current folder with ID     pydrime pwd
  --id-only   # Show only the folder ID     pydrime --json pwd      # Show details in
  JSON format

Options:
  --id-only  Output only the folder ID
  --help     Show this message and exit.
```

## `pydrime recent`

```text
Usage: pydrime recent [OPTIONS]

  List recently accessed files.

  Shows files that have been recently created or modified, ordered by date.

  Examples:     pydrime recent                          # List recent files     pydrime
  recent --page 2                 # List page 2 of recent files     pydrime recent
  --order-by updated_at    # Order by last update     pydrime recent --order-dir asc
  # Order ascending (oldest first)     pydrime recent -w 1593                  # List
  recent files in workspace 1593

Options:
  -w, --workspace INTEGER         Workspace ID
  -p, --page INTEGER              Page number (1-based)
  --page-size INTEGER             Number of items per page (default: 50)
  --order-by [created_at|updated_at|name|file_size]
                                  Field to order by (default: created_at)
  --order-dir [asc|desc]          Order direction (default: desc)
  --help                          Show this message and exit.
```

## `pydrime rename`

```text
Usage: pydrime rename [OPTIONS] ENTRY_IDENTIFIER NEW_NAME

  Rename a file or folder entry.

  ENTRY_IDENTIFIER: ID or name of the entry to rename NEW_NAME: New name for the entry

  Supports both numeric IDs and file/folder names. Names are resolved in the current
  working directory.

  Examples:     pydrime rename 480424796 newfile.txt         # Rename by ID     pydrime
  rename test1.txt newfile.txt         # Rename by name     pydrime rename drime_test
  my_folder          # Rename folder by name     pydrime rename test.txt file.txt -d
  "Desc"   # Rename with description

Options:
  -d, --description TEXT  New description for the entry
  --help                  Show this message and exit.
```

## `pydrime restore`

```text
Usage: pydrime restore [OPTIONS] ENTRY_IDS...

  Restore entries from the trash.

Options:
  --help  Show this message and exit.
```

## `pydrime rm`

```text
Usage: pydrime rm [OPTIONS] [ENTRY_IDENTIFIERS]...

  Delete or trash file and folder entries.

  ENTRY_IDENTIFIERS: Entry IDs, names, or glob patterns. Omit them with --empty-trash to
  permanently remove all trashed entries.

Options:
  --no-trash               Delete permanently (cannot be undone)
  --empty-trash            Permanently delete all trashed entries
  -y, --yes                Skip confirmation prompt
  -w, --workspace INTEGER  Workspace ID (uses default workspace if not specified)
  --help                   Show this message and exit.
```

## `pydrime server`

```text
Usage: pydrime server [OPTIONS] COMMAND [ARGS]...

  Start storage servers using Drime Cloud credentials.

  Commands for running various storage protocol servers backed by Drime Cloud. Currently
  supports:   - restic: REST server for restic backup software   - s3: S3-compatible
  server for AWS CLI, rclone, etc.   - webdav: WebDAV server for mounting as network
  drive

  Examples:     pydrime server restic                    # Start restic server on :8000
  pydrime server restic --listen :8001     # Custom port     pydrime server restic
  --append-only      # Read-only mode     pydrime server s3                        #
  Start S3 server on :9000     pydrime server s3 --workspace 1593       # Specific
  workspace     pydrime server webdav                    # Start WebDAV server on :8080
  pydrime server webdav --readonly         # Read-only WebDAV mount

Options:
  --help  Show this message and exit.

Commands:
  restic  Start a restic REST server backed by Drime Cloud.
  s3      Start an S3-compatible server backed by Drime Cloud.
  webdav  Start a WebDAV server backed by Drime Cloud.
```

## `pydrime server restic`

```text
Usage: pydrime server restic [OPTIONS]

  Start a restic REST server backed by Drime Cloud.

  This command starts a restic-compatible REST server that stores backup data in Drime
  Cloud. It uses your pydrime configuration for authentication.

  Authentication:     By default, authentication is DISABLED for convenience.     To
  enable authentication, use --htpasswd-file option.

  Examples:     pydrime server restic         Start server on port 8000 without
  authentication

      pydrime server restic --listen :9000         Start server on custom port 9000

      pydrime server restic --htpasswd-file /path/to/.htpasswd         Start server with
      HTTP basic authentication

      pydrime server restic --append-only         Start server in append-only mode (no
      deletes)

      pydrime server restic --workspace 1593         Use specific workspace instead of
      default

      pydrime server restic --tls --tls-cert cert.pem --tls-key key.pem         Start
      server with TLS/HTTPS support

Options:
  --listen TEXT            listen address
  --no-auth                disable .htpasswd authentication (default: disabled)
  --htpasswd-file TEXT     location of .htpasswd file (enables auth)
  --tls                    turn on TLS support
  --tls-cert TEXT          TLS certificate path
  --tls-key TEXT           TLS key path
  --append-only            enable append only mode
  --private-repos          users can only access their private repo
  --debug                  output debug messages
  --log TEXT               write HTTP requests in combined log format (use "-" for
                           stdout)
  --prometheus             enable Prometheus metrics
  --prometheus-no-auth     disable auth for Prometheus /metrics endpoint
  --no-verify-upload       do not verify integrity of uploaded data
  -w, --workspace INTEGER  Workspace ID (uses pydrime default if not specified)
  --help                   Show this message and exit.
```

## `pydrime server s3`

```text
Usage: pydrime server s3 [OPTIONS]

  Start an S3-compatible server backed by Drime Cloud.

  This command starts a local S3-compatible server that uses your Drime Cloud storage as
  the backend. You can then use any S3-compatible client (aws-cli, rclone, s3cmd, etc.)
  to access your Drime files.

  Authentication:     By default, authentication is DISABLED for convenience.     To
  enable authentication, remove --no-auth and set custom credentials.

  Examples:     pydrime server s3         Start server on port 9000 without
  authentication

      pydrime server s3 --listen :9001         Start server on custom port 9001

      pydrime server s3 --access-key-id mykey --secret-access-key mysecret         Start
      with custom credentials (auth enabled)

      pydrime server s3 --root-folder /backup         Limit access to specific folder

      pydrime server s3 --workspace 123         Use specific workspace instead of
      default

Options:
  --listen TEXT             Listen address (e.g., :9000, localhost:9000, 0.0.0.0:9000)
                            [default: :9000]
  --access-key-id TEXT      AWS access key ID for authentication  [default: minioadmin]
  --secret-access-key TEXT  AWS secret access key for authentication  [default:
                            minioadmin]
  --region TEXT             AWS region name  [default: us-east-1]
  --no-auth                 Disable authentication (allows anonymous access)  [default:
                            True]
  -w, --workspace INTEGER   Workspace ID (uses pydrime default if not specified)
  --root-folder TEXT        Root folder path in Drime to limit S3 access scope
  --debug                   Enable debug logging
  --help                    Show this message and exit.
```

## `pydrime server webdav`

```text
Usage: pydrime server webdav [OPTIONS]

  Start a WebDAV server backed by Drime Cloud.

  This command starts a local WebDAV server that uses your Drime Cloud storage as the
  backend. You can then mount it as a network drive on Windows, macOS, or Linux.

  Authentication:     By default, authentication is DISABLED for convenience.     To
  enable authentication, provide both --username and --password.

  Examples:     pydrime server webdav         Start server on 0.0.0.0:8080 without
  authentication

      pydrime server webdav --port 9090         Start server on custom port 9090

      pydrime server webdav --username user --password pass         Start with
      authentication enabled

      pydrime server webdav --readonly         Start in read-only mode (no modifications
      allowed)

      pydrime server webdav --workspace 123         Use specific workspace instead of
      default

      pydrime server webdav --ssl-cert cert.pem --ssl-key key.pem         Start with
      HTTPS support

Options:
  --host TEXT              Host address to bind to  [default: 0.0.0.0]
  --port INTEGER           Port number to listen on  [default: 8080]
  --username TEXT          WebDAV username for authentication (omit for anonymous
                           access)
  --password TEXT          WebDAV password for authentication
  --no-auth                Disable authentication (allows anonymous access)  [default:
                           True]
  --readonly               Enable read-only mode (no writes allowed)
  -w, --workspace INTEGER  Workspace ID (uses pydrime default if not specified)
  --cache-ttl FLOAT        Cache TTL in seconds for Drime backend  [default: 300.0]
  --max-file-size INTEGER  Maximum file size in bytes (default: 5GB)
  --ssl-cert PATH          Path to SSL certificate file (for HTTPS)
  --ssl-key PATH           Path to SSL private key file (for HTTPS)
  -v, --verbose            Increase verbosity (-v, -vv, -vvv for more detail)
  --help                   Show this message and exit.
```

## `pydrime share`

```text
Usage: pydrime share [OPTIONS] ENTRY_IDENTIFIERS...

  Create a shareable link for file(s) or folder(s).

  ENTRY_IDENTIFIERS: One or more IDs, names, or glob patterns of entries to share

  Supports numeric IDs, file/folder names, and glob patterns (*, ?, []). Names are
  resolved in the current working directory.

  Glob patterns:     * matches any sequence of characters     ? matches any single
  character     [abc] matches any character in the set

  Examples:     pydrime share 480424796                   # Share by ID     pydrime
  share test1.txt                   # Share by name     pydrime share drime_test
  # Share folder by name     pydrime share test.txt -p mypass123       # Share with
  password     pydrime share test.txt -e 2025-12-31      # Share with expiration
  pydrime share test.txt --allow-edit       # Allow editing     pydrime share "*.txt"
  # Share all .txt files     pydrime share "doc*"                      # Share entries
  starting with doc     pydrime share file1.txt file2.txt         # Share multiple files

Options:
  -p, --password TEXT  Optional password for the link
  -e, --expires TEXT   Expiration date (format: 2025-12-31T23:59:59.000000Z)
  --allow-edit         Allow editing through the link
  --allow-download     Allow downloading through the link
  --help               Show this message and exit.
```

## `pydrime starred`

```text
Usage: pydrime starred [OPTIONS]

  List starred files and folders.

  Shows files and folders that have been marked as starred/favorites.

  Examples:     pydrime starred                          # List starred files
  pydrime starred --page 2                 # List page 2 of starred files     pydrime
  starred --order-by name          # Order by name     pydrime starred --order-dir asc
  # Order ascending     pydrime starred -w 1593                  # List starred in
  workspace 1593

Options:
  -w, --workspace INTEGER         Workspace ID
  -p, --page INTEGER              Page number (1-based)
  --page-size INTEGER             Number of items per page (default: 50)
  --order-by [created_at|updated_at|name|file_size]
                                  Field to order by (default: updated_at)
  --order-dir [asc|desc]          Order direction (default: desc)
  --help                          Show this message and exit.
```

## `pydrime stat`

```text
Usage: pydrime stat [OPTIONS] IDENTIFIER

  Show detailed statistics for a file or folder.

  IDENTIFIER: File/folder path, name, hash, or numeric ID

  Supports paths (folder/file.txt), names (resolved in current directory), numeric IDs,
  and hashes.

  Examples:     pydrime stat my-file.txt             # By name in current folder
  pydrime stat myfolder/my-file.txt    # By path     pydrime stat 480424796
  # By numeric ID     pydrime stat NDgwNDI0Nzk2fA          # By hash     pydrime stat
  "My Documents"          # Folder by name

Options:
  --help  Show this message and exit.
```

## `pydrime status`

```text
Usage: pydrime status [OPTIONS]

  Check API key validity and connection status.

  Verifies that your API key is valid and displays information about the logged-in user.

Options:
  --help  Show this message and exit.
```

## `pydrime sync`

```text
Usage: pydrime sync [OPTIONS] [PATH]

  Sync files between local directory and Drime Cloud.

  PATH: Local directory to sync OR literal sync pair in format:
  /local/path:syncMode:/remote/path

  Canonical Sync Modes:   - twoWay (tw): Mirror changes in both directions   -
  sourceToDestination (std, localToCloud): Apply local changes to Drime only   -
  sourceBackup (sb, localBackup): Upload without remote deletion   - destinationToSource
  (dts, cloudToLocal): Apply Drime changes locally only   - destinationBackup (db,
  cloudBackup): Download without local deletion

  Ignore Files (.pydrignore):   Place a .pydrignore file in any directory to exclude
  files from sync.   Uses gitignore-style patterns (similar to Kopia's .kopiaignore).

    Supported patterns:     # Comment lines start with #     *.log           - Ignore
    all .log files anywhere     /logs           - Ignore 'logs' only at root directory
    temp/           - Ignore directories named 'temp'     !important.log  - Un-ignore
    important.log (negation)     *.db*           - Ignore files with .db in extension
    **/cache/**     - Ignore any 'cache' directory and contents     [a-z]*.tmp      -
    Character ranges and wildcards     ?tmp.db         - ? matches exactly one character

    Hierarchical: .pydrignore files in subdirectories only apply to that   subtree and
    can override parent rules using negation (!).

  JSON Config Format (--config):   A JSON file containing a list of sync pair objects:
  [     {       "storage": "My Team",              // optional, workspace ID
  // or name                                          // (default: uses configured
  // default workspace)                                          // Note: "workspace" is
  also                                          // accepted as an alias       "local":
  "/path/to/local",         // required       "remote": "remote/path",           //
  required       "syncMode": "twoWay",              // required
  "disableLocalTrash": false,        // optional, default: false       "ignore":
  ["*.tmp"],               // optional, CLI patterns
  //(in addition to .pydrignore)       "excludeDotFiles": false           // optional,
  default: false     }   ]

  Examples:     # Directory path with default two-way sync     pydrime sync ./my_folder
  pydrime sync ./docs -r remote_docs

      # Literal sync pairs with explicit modes     pydrime sync
      /home/user/docs:twoWay:/Documents     pydrime sync
      /home/user/pics:sourceToDestination:/Pictures     pydrime sync
      ./local:sourceBackup:/Backup     pydrime sync
      ./data:destinationToSource:/CloudData     pydrime sync
      ./archive:destinationBackup:/Archive

      # With abbreviations     pydrime sync /home/user/pics:tw:/Pictures     pydrime
      sync ./backup:std:/CloudBackup     pydrime sync ./local:sb:/Backup

      # JSON config file with multiple sync pairs     pydrime sync --config
      sync_pairs.json     pydrime sync -C sync_pairs.json --dry-run

      # Other options     pydrime sync . -w 5                          # Sync in
      workspace 5     pydrime sync ./data --dry-run                # Preview sync
      changes     pydrime sync ./data -b 100                   # Process 100 files per
      batch     pydrime sync ./data --no-streaming           # Scan all files upfront
      pydrime sync ./data --validate               # Validate files after sync

Options:
  -r, --remote-path TEXT          Remote destination path
  -w, --workspace INTEGER         Workspace ID (uses default workspace if not specified)
  -C, --config PATH               JSON config file with list of sync pairs
  --dry-run                       Show what would be synced without syncing
  --no-progress                   Disable progress bars
  -c, --chunk-size INTEGER        Multipart chunk size in MB (default: 5MB)
  -m, --multipart-threshold INTEGER
                                  Multipart threshold in MB (default: 5MB)
  -b, --batch-size INTEGER        Number of remote files to process per batch in
                                  streaming mode (default: 50)
  --no-streaming                  Disable streaming mode (scan all files upfront instead
                                  of batch processing)
  --workers INTEGER               Number of parallel workers for uploads/downloads
                                  (default: 1)
  --start-delay FLOAT             Delay in seconds between starting each parallel
                                  operation (default: 0.0)
  --validate                      Validate cloud files after sync (check file size and
                                  users field)
  --help                          Show this message and exit.
```

## `pydrime trash`

```text
Usage: pydrime trash [OPTIONS]

  List deleted files and folders in trash.

  Shows files and folders that have been deleted and are in the trash.

  Examples:     pydrime trash                          # List trashed files     pydrime
  trash --page 2                 # List page 2 of trashed files     pydrime trash
  --order-by name          # Order by name     pydrime trash --order-dir asc          #
  Order ascending     pydrime trash -w 1593                  # List trash in workspace
  1593

Options:
  -w, --workspace INTEGER         Workspace ID
  -p, --page INTEGER              Page number (1-based)
  --page-size INTEGER             Number of items per page (default: 50)
  --order-by [created_at|updated_at|name|file_size]
                                  Field to order by (default: updated_at)
  --order-dir [asc|desc]          Order direction (default: desc)
  --help                          Show this message and exit.
```

## `pydrime update-entry`

```text
Usage: pydrime update-entry [OPTIONS] ENTRY_IDENTIFIER

  Update a file or folder entry by ID or name.

  At least one of ``--name`` or ``--description`` must be provided.

Options:
  --name TEXT          New file or folder name
  --description TEXT   New description
  --workspace INTEGER  Workspace ID
  --help               Show this message and exit.
```

## `pydrime upload`

```text
Usage: pydrime upload [OPTIONS] PATH

  Upload a file or directory to Drime Cloud.

  PATH: Local file or directory to upload

  Ignore Files (.pydrignore):   When uploading a directory, you can place a .pydrignore
  file in any   directory to exclude files from upload. Uses gitignore-style patterns.

    Example .pydrignore:     # Ignore all log files     *.log     # Ignore temp
    directories     temp/     # But include important.log     !important.log

  Examples:     pydrime upload ./data                  # Upload directory     pydrime
  upload ./data --validate       # Upload and validate

Options:
  -r, --remote-path TEXT          Remote destination path
  -w, --workspace INTEGER         Workspace ID (uses default workspace if not specified)
  --dry-run                       Show what would be uploaded without uploading
  --on-duplicate [ask|replace|rename|skip]
                                  What to do when duplicate files are detected (default:
                                  ask)
  -j, --workers INTEGER           Number of parallel workers (default: 1, use 4-8 for
                                  parallel uploads)
  --no-progress                   Disable progress bars
  --simple-progress               Use simple text progress (no spinners/animations,
                                  suitable for CI/CD or piped output)
  -c, --chunk-size INTEGER        Multipart chunk size in MB (default: 5MB)
  -m, --multipart-threshold INTEGER
                                  Multipart threshold in MB (default: 5MB)
  --start-delay FLOAT             Delay in seconds between starting each parallel upload
                                  (default: 0.0)
  --validate                      Validate cloud files after upload (check file size and
                                  users field)
  --sha256                        Declare a local SHA-256 as upload metadata (not
                                  verified)
  --verify-integrity              Verify each uploaded Drime entry against its local
                                  SHA-256 digest
  --help                          Show this message and exit.
```

## `pydrime usage`

```text
Usage: pydrime usage [OPTIONS]

  Display storage space usage information.

Options:
  --workspace INTEGER  Workspace ID
  --help               Show this message and exit.
```

## `pydrime validate`

```text
Usage: pydrime validate [OPTIONS] PATH

  Validate that local files/folders are uploaded with correct size.

  PATH: Local file or directory to validate

  Checks if every file in the given path exists in Drime Cloud, has the same size as the
  local file, and has the users field set (indicating a complete upload).

  Files without the users field are flagged as incomplete uploads, which can occur due
  to race conditions during parallel uploads.

  Examples:     pydrime validate drime_test              # Validate folder     pydrime
  validate drime_test/test1.txt    # Validate single file     pydrime validate . -w 5
  # Validate current dir in workspace 5     pydrime validate /path/to/local -r
  remote_folder  # Validate with remote path

Options:
  -r, --remote-path TEXT   Remote destination path
  -w, --workspace INTEGER  Workspace ID (uses default workspace if not specified)
  --help                   Show this message and exit.
```

## `pydrime vault`

```text
Usage: pydrime vault [OPTIONS] COMMAND [ARGS]...

  Manage encrypted vault storage.

  Commands for working with your encrypted vault.

  Examples:     pydrime vault show                # Show vault info     pydrime vault ls
  # List vault root     pydrime vault ls Test1            # List folder by name

Options:
  --help  Show this message and exit.

Commands:
  download  Download files or folders from the vault.
  lock      Lock the vault and clear password from shell session.
  ls        List files and folders in the vault.
  rm        Delete a file or folder from the vault.
  show      Show vault information.
  sync      Sync files between local directory and encrypted vault.
  unlock    Unlock the vault for the current shell session.
  upload    Upload files or folders to the vault with encryption.
```

## `pydrime vault download`

```text
Usage: pydrime vault download [OPTIONS] FILE_IDENTIFIERS...

  Download files or folders from the vault.

  Downloads encrypted files from your vault and decrypts them locally. Supports glob
  patterns (* ? []) to match multiple files. Folders are downloaded recursively with
  their directory structure preserved. You will be prompted for your vault password.

  FILE_IDENTIFIERS: File/folder paths, names, IDs, hashes, or glob patterns

  Examples:     pydrime vault download document.pdf              # Download file from
  root     pydrime vault download Test1                     # Download entire folder
  pydrime vault download Test1/document.pdf        # Download from subfolder     pydrime
  vault download 34431                     # Download by ID     pydrime vault download
  doc.pdf -o ./output      # Download to directory     pydrime vault download "*.txt"
  # Download all .txt files     pydrime vault download "doc*" "*.pdf"            #
  Multiple patterns

Options:
  -o, --output PATH    Output directory (default: current directory)
  -p, --password TEXT  Vault password (will prompt if not provided)
  --help               Show this message and exit.
```

## `pydrime vault lock`

```text
Usage: pydrime vault lock [OPTIONS]

  Lock the vault and clear password from shell session.

  Outputs shell commands to unset the vault password environment variable.

  Usage (bash/zsh):     eval $(pydrime vault lock)

  Usage (fish):     pydrime vault lock | source

Options:
  --help  Show this message and exit.
```

## `pydrime vault ls`

```text
Usage: pydrime vault ls [OPTIONS] [FOLDER_IDENTIFIER]

  List files and folders in the vault.

  Lists encrypted files and folders stored in your vault. Use --decrypt to show
  decrypted file names (requires password).

  FOLDER_IDENTIFIER: Folder name, ID, or hash to list (default: root)

  Examples:     pydrime vault ls                  # List root vault folder     pydrime
  vault ls Test1            # List folder by name     pydrime vault ls 34430
  # List folder by ID     pydrime vault ls MzQ0MzB8cGFkZA   # List folder by hash
  pydrime vault ls --page 2         # Show page 2 of results     pydrime vault ls
  --order-by name  # Sort by name     pydrime vault ls --decrypt        # Show decrypted
  file names

Options:
  -p, --page INTEGER              Page number (default: 1)
  --page-size INTEGER             Number of items per page (default: 50)
  --order-by [updated_at|created_at|name|file_size]
                                  Field to order by (default: updated_at)
  --order [asc|desc]              Order direction (default: desc)
  -d, --decrypt                   Decrypt file names (will prompt for password)
  --password TEXT                 Vault password for decryption (will prompt if not
                                  provided)
  --help                          Show this message and exit.
```

## `pydrime vault rm`

```text
Usage: pydrime vault rm [OPTIONS] FILE_IDENTIFIER

  Delete a file or folder from the vault.

  By default, files are moved to trash. Use --no-trash to delete permanently.

  FILE_IDENTIFIER: File or folder name, ID, or hash to delete

  Examples:     pydrime vault rm secret.txt                # Move to trash     pydrime
  vault rm secret.txt --no-trash     # Delete permanently     pydrime vault rm 34431
  # Delete by ID     pydrime vault rm MzQ0MzF8cGFkZA            # Delete by hash
  pydrime vault rm MyFolder -y               # Skip confirmation

Options:
  --no-trash  Delete permanently instead of moving to trash
  -y, --yes   Skip confirmation prompt
  --help      Show this message and exit.
```

## `pydrime vault show`

```text
Usage: pydrime vault show [OPTIONS]

  Show vault information.

  Displays metadata about your encrypted vault including ID and timestamps.

  Examples:     pydrime vault show                # Show vault info

Options:
  --help  Show this message and exit.
```

## `pydrime vault sync`

```text
Usage: pydrime vault sync [OPTIONS] [PATH]

  Sync files between local directory and encrypted vault.

  PATH: Local directory to sync OR literal sync pair in format:
  /local/path:syncMode:/remote/path

  Canonical Sync Modes:   - twoWay (tw): Mirror changes in both directions   -
  sourceToDestination (std, localToCloud): Apply local changes to the vault only   -
  sourceBackup (sb, localBackup): Upload to vault without remote deletion   -
  destinationToSource (dts, cloudToLocal): Apply vault changes locally only   -
  destinationBackup (db, cloudBackup): Download from vault without local deletion

  Ignore Files (.pydrignore):   Place a .pydrignore file in any directory to exclude
  files from sync.   Uses gitignore-style patterns (similar to Kopia's .kopiaignore).

    Supported patterns:     # Comment lines start with #     *.log           - Ignore
    all .log files anywhere     /logs           - Ignore 'logs' only at root directory
    temp/           - Ignore directories named 'temp'     !important.log  - Un-ignore
    important.log (negation)     *.db*           - Ignore files with .db in extension
    **/cache/**     - Ignore any 'cache' directory and contents     [a-z]*.tmp      -
    Character ranges and wildcards     ?tmp.db         - ? matches exactly one character

    Hierarchical: .pydrignore files in subdirectories only apply to that   subtree and
    can override parent rules using negation (!).

  Examples:     # Directory path with default two-way sync     pydrime vault sync
  ./my_folder     pydrime vault sync ./docs -r remote_docs

      # Literal sync pairs with explicit modes     pydrime vault sync
      /home/user/docs:twoWay:/Documents     pydrime vault sync
      /home/user/pics:sourceToDestination:/Pictures     pydrime vault sync
      ./local:sourceBackup:/Backup     pydrime vault sync
      ./data:destinationToSource:/CloudData     pydrime vault sync
      ./archive:destinationBackup:/Archive

      # With abbreviations     pydrime vault sync /home/user/pics:tw:/Pictures
      pydrime vault sync ./backup:std:/CloudBackup     pydrime vault sync
      ./local:sb:/Backup

      # Other options     pydrime vault sync . -f MyFolder            # Sync to vault
      folder     pydrime vault sync ./data --dry-run         # Preview sync changes
      pydrime vault sync ./data -b 100            # Process 100 files per batch
      pydrime vault sync ./data --no-streaming    # Scan all files upfront

Options:
  -r, --remote-path TEXT          Remote destination path in vault
  -f, --folder TEXT               Target folder name, ID, or hash in vault (default:
                                  root)
  -p, --password TEXT             Vault password (will prompt if not provided)
  -C, --config PATH               JSON config file with list of sync pairs
  --dry-run                       Show what would be synced without syncing
  --no-progress                   Disable progress bars
  -c, --chunk-size INTEGER        Multipart chunk size in MB (default: 5MB)
  -m, --multipart-threshold INTEGER
                                  Multipart threshold in MB (default: 5MB)
  -b, --batch-size INTEGER        Number of remote files to process per batch in
                                  streaming mode (default: 50)
  --no-streaming                  Disable streaming mode (scan all files upfront instead
                                  of batch processing)
  --workers INTEGER               Number of parallel workers for uploads/downloads
                                  (default: 1)
  --start-delay FLOAT             Delay in seconds between starting each parallel
                                  operation (default: 0.0)
  --help                          Show this message and exit.
```

## `pydrime vault unlock`

```text
Usage: pydrime vault unlock [OPTIONS]

  Unlock the vault for the current shell session.

  Prompts for your vault password and outputs shell commands to set an environment
  variable. The password is stored in memory only and never written to disk.

  Usage (bash/zsh):     eval $(pydrime vault unlock)

  Usage (fish):     pydrime vault unlock | source

  After unlocking, vault commands won't prompt for password. Use 'pydrime vault lock' to
  clear the password from your session.

Options:
  --help  Show this message and exit.
```

## `pydrime vault upload`

```text
Usage: pydrime vault upload [OPTIONS] FILE_PATHS...

  Upload files or folders to the vault with encryption.

  Encrypts local files and uploads them to your encrypted vault. Supports glob patterns
  (* ? []) to match multiple files. Folders are uploaded recursively with their
  directory structure preserved. You will be prompted for your vault password.

  FILE_PATHS: Paths to local files, folders, or glob patterns to upload

  Examples:     pydrime vault upload secret.txt                    # Upload file to
  vault root     pydrime vault upload mydir                         # Upload entire
  folder     pydrime vault upload document.pdf -f MyFolder      # Upload to folder
  pydrime vault upload photo.jpg -p mypassword       # With password option     pydrime
  vault upload "*.txt"                       # Upload all .txt files     pydrime vault
  upload "doc*" "*.pdf"                # Multiple patterns

Options:
  -f, --folder TEXT    Target folder name, ID, or hash in vault (default: root)
  -p, --password TEXT  Vault password (will prompt if not provided)
  --help               Show this message and exit.
```

## `pydrime whoami`

```text
Usage: pydrime whoami [OPTIONS]

  Show the authenticated Drime user.

Options:
  --help  Show this message and exit.
```

## `pydrime workspace`

```text
Usage: pydrime workspace [OPTIONS] [COMMAND] [ARGS]...

  Manage Drime workspaces.

Options:
  --help  Show this message and exit.

Commands:
  avatar  Upload a workspace avatar image.
  create  Create a workspace without changing the active selection.
  delete  Delete a team workspace after explicit confirmation.
  list    List accessible workspaces.
  rename  Rename a team workspace by ID or name.
  roles   List available workspace roles.
  show    Show workspace details, defaulting to the configured workspace.
  stats   Show aggregate file statistics for a workspace.
  use     Select a workspace by ID or name, or assert a locked profile's workspace.
```

## `pydrime workspace avatar`

```text
Usage: pydrime workspace avatar [OPTIONS] WORKSPACE_TARGET IMAGE

  Upload a workspace avatar image.

Options:
  --help  Show this message and exit.
```

## `pydrime workspace create`

```text
Usage: pydrime workspace create [OPTIONS] NAME

  Create a workspace without changing the active selection.

Options:
  --help  Show this message and exit.
```

## `pydrime workspace delete`

```text
Usage: pydrime workspace delete [OPTIONS] WORKSPACE_TARGET

  Delete a team workspace after explicit confirmation.

Options:
  -y, --yes  Skip the confirmation prompt
  --help     Show this message and exit.
```

## `pydrime workspace list`

```text
Usage: pydrime workspace list [OPTIONS]

  List accessible workspaces.

Options:
  --help  Show this message and exit.
```

## `pydrime workspace rename`

```text
Usage: pydrime workspace rename [OPTIONS] WORKSPACE_TARGET NEW_NAME

  Rename a team workspace by ID or name.

Options:
  --help  Show this message and exit.
```

## `pydrime workspace roles`

```text
Usage: pydrime workspace roles [OPTIONS]

  List available workspace roles.

Options:
  --help  Show this message and exit.
```

## `pydrime workspace show`

```text
Usage: pydrime workspace show [OPTIONS] [WORKSPACE_TARGET]

  Show workspace details, defaulting to the configured workspace.

Options:
  --help  Show this message and exit.
```

## `pydrime workspace stats`

```text
Usage: pydrime workspace stats [OPTIONS] [WORKSPACE_TARGET]

  Show aggregate file statistics for a workspace.

Options:
  --help  Show this message and exit.
```

## `pydrime workspace use`

```text
Usage: pydrime workspace use [OPTIONS] WORKSPACE_TARGET

  Select a workspace by ID or name, or assert a locked profile's workspace.

Options:
  --help  Show this message and exit.
```
