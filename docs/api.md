# Python API Reference

This page documents the PyDrime Python API for programmatic access to Drime Cloud.

## DrimeClient

```{autoclass} pydrime.api.DrimeClient
:members:
:undoc-members:
:show-inheritance:
```

## Quick Start

```python
from pydrime import DrimeClient
from pathlib import Path

# Initialize the client
client = DrimeClient(api_key="your_api_key_here")

# Or use environment variable DRIME_API_KEY
client = DrimeClient()
```

## Upload Operations

### Upload a File

```python
from pathlib import Path

# Simple upload
result = client.upload_file(Path("myfile.txt"))
print(f"File uploaded: {result['fileEntry']['id']}")

# Upload with custom path
result = client.upload_file(
    Path("myfile.txt"),
    relative_path="folder/subfolder/myfile.txt"
)

# Upload to workspace
result = client.upload_file(
    Path("myfile.txt"),
    workspace_id=123
)
```

`calculate_sha256=True` on `DrimeClient.upload_file()` computes a local digest and sends
it as client-declared `fileHash` metadata. This is not a server verification result.

### Upload with Progress Callback

```python
def progress_callback(bytes_uploaded, total_bytes):
    percent = (bytes_uploaded / total_bytes) * 100
    print(f"Progress: {percent:.1f}%")

result = client.upload_file(
    Path("largefile.zip"),
    progress_callback=progress_callback
)
```

### Multipart Upload

Files larger than the default 30 MiB threshold use multipart upload. Files at or below
the threshold use a single-request upload. If an upload is interrupted, retry with the
same unchanged local file, destination, workspace, credentials, and chunk size to
resume. The client queries the server for completed parts and uploads only the missing
parts. Session metadata is saved under `~/.config/pydrime/multipart`.

```python
# Automatically uses multipart for large files
result = client.upload_file(Path("largefile.zip"))

# Force multipart upload threshold
result = client.upload_file(
    Path("myfile.txt"),
    use_multipart_threshold=10 * 1024 * 1024  # 10MB
)
```

## File Entry Operations

### List Files

```python
# List all files
result = client.get_file_entries()
for entry in result['data']:
    print(f"{entry['name']} - {entry['type']}")

# List files in specific folder
result = client.get_file_entries(parent_ids=[12345])

# Search files
result = client.get_file_entries(query="report")

# Filter by type
result = client.get_file_entries(entry_type="image")

# Convenience method
result = client.list_files(parent_id=12345, query="test")
```

### Update File Entry

```python
# Rename file
result = client.update_file_entry(
    entry_id=12345,
    name="New Name.txt"
)

# Update description
result = client.update_file_entry(
    entry_id=12345,
    description="Updated description"
)
```

### Delete Files

```python
# Move to trash
result = client.delete_file_entries([12345, 67890])

# Delete permanently
result = client.delete_file_entries(
    [12345],
    delete_forever=True
)
```

### Move and Duplicate

```python
# Move files to folder
result = client.move_file_entries(
    entry_ids=[12345, 67890],
    destination_id=99999
)

# Move to root
result = client.move_file_entries(
    entry_ids=[12345],
    destination_id=None
)

# Duplicate files
result = client.duplicate_file_entries(
    entry_ids=[12345],
    destination_id=99999
)
```

### Restore from Trash

```python
result = client.restore_file_entries([12345, 67890])
```

## Folder Operations

### Create Folder

```python
# Create in root
result = client.create_folder("My Folder")
folder_id = result['folder']['id']

# Create in parent folder
result = client.create_folder(
    name="Subfolder",
    parent_id=12345
)

# Convenience method
result = client.create_directory("My Directory")
```

## File Metadata, Hashes, and Integrity

`set_file_metadata` writes modification time (Unix epoch milliseconds), EXIF data, and
Live Photo content identifiers. The Live Photo identifier is write metadata and is not
assumed to be present in file-entry responses.

`FileEntry` also models optional `file_hash`, `thumbnail_url`, `client_last_modified`,
and `captured_at` response fields. These fields may be absent when Drime does not return
them.

### Integrity Semantics

Persistence and workflow boundaries for exact-entry evidence and the local inventory are
described in {doc}`inventory-integrity-workflows`.

`check_file_hash` performs a workspace-wide lookup for matching declared hash metadata.
It does not prove that a particular entry ID contains the matching bytes. The low-level
`DrimeClient.verify_file_integrity` method remains available and returns Drime's raw
response. For provider-level interpretation, use `IntegrityService`:

```python
from pydrime import DrimeClient, IntegrityService, IntegrityStatus

client = DrimeClient(api_key="...")
integrity = IntegrityService(client)
result = integrity.verify_entry(entry_id=123, expected_sha256="a" * 64)

if result.status is IntegrityStatus.VERIFIED:
    print(result.server_sha256)
```

`IntegrityService` returns a typed result. A valid explicit negative with a different
server hash is `MISMATCH`. Malformed or contradictory successful responses are
`UNVERIFIED`. Only a true `verified` value paired with a valid matching `serverHash` is
`VERIFIED`. Mismatches are results, not HTTP exceptions; transport, authentication, and
policy failures continue to raise the existing client exceptions.

`IntegrityService.verify_file(entry_id, path)` streams and hashes the local file once,
then verifies that digest against the exact entry ID through `verify_entry`. Local file
errors remain local I/O errors, and API errors continue to propagate unchanged.

`FileEntry.hash` is Drime's opaque provider identifier used for downloads. In contrast,
`FileEntry.file_hash` is declared SHA-256 metadata whose provenance may be client
supplied. Its presence alone does not establish that Drime independently verified the
stored object. The sync adapter keeps this metadata accessible but does not advertise
arbitrary `file_hash` values as verified content hashes.

Upload `verify_upload` checks response completeness/metadata, currently file size and
users. It is not the exact-entry server-side `verify-integrity` content check.

```{autoclass} pydrime.integrity.IntegrityService
:members:
```

```{autoclass} pydrime.integrity.IntegrityVerification
:members:
```

```{autoclass} pydrime.integrity.IntegrityStatus
:members:
```

### Verified Upload

`VerifiedUploadService` computes one local SHA-256, uploads without a client-declared
`fileHash`, extracts the exact returned `fileEntry.id`, and verifies that entry. It
returns `VERIFIED`, `MISMATCH`, or `UNVERIFIED` as a semantic result. It never looks up
a replacement entry by path or name, and it does not delete or retry the remote upload.

If the verification API request fails after upload, `PostUploadVerificationError`
retains the entry ID, local digest, upload response, and chained cause. The remote
object is left in place for caller-directed reconciliation.

```python
from pathlib import Path
from pydrime import DrimeClient, IntegrityStatus, VerifiedUploadService

client = DrimeClient(api_key="...")
result = VerifiedUploadService(client).upload_file(
    Path("report.pdf"),
    parent_id=0,
    relative_path="report.pdf",
    workspace_id=0,
)
if result.verification.status is IntegrityStatus.VERIFIED:
    print(result.entry_id, result.local_sha256)
```

```{autoclass} pydrime.verified_upload.VerifiedUploadService
:members:
```

```{autoclass} pydrime.verified_upload.VerifiedUploadResult
:members:
```

```{autoclass} pydrime.exceptions.PostUploadVerificationError
:no-index:
:members:
```

Additional file and folder methods include `move_file_entries`,
`duplicate_file_entries`, `restore_file_entries`, `extract_archive`,
`delete_file_entries` (including `empty_trash=True`), `get_file_tags`,
`get_file_backup_history`, `convert_file`, `get_user_folders`, `get_folder_count`,
`get_folder_path`, and `get_available_name`. Available-name lookup can be scoped to a
parent folder and workspace.

## Download Operations

### Download File

```python
from pathlib import Path

# Download by hash
saved_path = client.download_file("abc123hash")
print(f"Downloaded to: {saved_path}")

# Download to specific path
saved_path = client.download_file(
    "abc123hash",
    output_path=Path("/path/to/save/file.txt")
)
```

## Sharing Operations

### Share with Users

```python
# Share file with users
result = client.share_entry(
    entry_id=12345,
    emails=["user1@example.com", "user2@example.com"],
    permissions=["view", "download"]
)

# Change permissions
result = client.change_permissions(
    entry_id=12345,
    user_id=67890,
    permissions=["view", "edit", "download"]
)

# Unshare
result = client.unshare_entry(
    entry_id=12345,
    user_id=67890
)
```

### Shareable Links

```python
# Create shareable link
result = client.create_shareable_link(entry_id=12345)
link_hash = result['link']['hash']
print(f"Share link: https://dri.me/{link_hash}")

# With password
result = client.create_shareable_link(
    entry_id=12345,
    password="secret123"
)

# With expiration
result = client.create_shareable_link(
    entry_id=12345,
    expires_at="2025-12-31T23:59:59.000000Z"
)

# With permissions
result = client.create_shareable_link(
    entry_id=12345,
    allow_edit=True,
    allow_download=True
)

# Get existing link
result = client.get_shareable_link(entry_id=12345)

# Update link
result = client.update_shareable_link(
    entry_id=12345,
    password="newpassword"
)

# Delete link
result = client.delete_shareable_link(entry_id=12345)
```

## Starring Operations

```python
# Star files
result = client.star_entries([12345, 67890])

# Unstar files
result = client.unstar_entries([12345, 67890])

# List starred files
result = client.get_file_entries(starred_only=True)
```

## Workspace Operations

The client returns Drime's response payloads without reshaping them. Current user and
workspace responses include the `user`, `workspaces`, or `workspace` wrapper shown here:

```python
import base64
from pathlib import Path
# Current user
user = client.get_logged_user()["user"]
print(user["display_name"], user["email"])

# List workspaces
for workspace in client.get_workspaces()["workspaces"]:
    print(workspace["id"], workspace["name"])

# Create, inspect, and rename a workspace
created = client.create_workspace("Research")["workspace"]
workspace_id = created["id"]
workspace = client.get_workspace(workspace_id)["workspace"]
renamed = client.update_workspace(workspace_id, "Research Team")["workspace"]

# Get workspace roles from the paginated response
roles = client.get_workspace_roles()["pagination"]["data"]

# Read flat storage usage and file statistics
usage = client.get_space_usage(workspace_id=workspace_id)
stats = client.get_workspace_file_stats(workspace_id=workspace_id)
print(f"Used: {usage['used']}")
print(f"Available: {usage['available']}")
print(f"Files: {stats['files']}, bytes: {stats['size']}")

# Upload an avatar data URL

avatar_bytes = Path("avatar.png").read_bytes()
avatar = "data:image/png;base64," + base64.b64encode(avatar_bytes).decode("ascii")
client.upload_workspace_avatar(workspace_id, avatar)

# Delete a workspace
client.delete_workspace(workspace_id)
```

`delete_workspace()` handles Drime's documented `POST /workspace/{id}?_method=DELETE`
transport form internally. `upload_workspace_avatar()` sends its avatar data URL in a
JSON request body.

Workspace IDs can also be passed to `get_space_usage()` and
`get_workspace_file_stats()`. The personal workspace convention is ID `0`.

## Authentication

### Login

```python
# Login to get access token
result = client.login(
    email="user@example.com",
    password="password123",
    device_name="my-app"
)
access_token = result['user']['access_token']

# Use token for subsequent requests
client = DrimeClient(api_key=access_token)
```

### Register

```python
# Register new account
result = client.register(
    email="newuser@example.com",
    password="password123",
    device_name="my-app"
)
access_token = result['user']['access_token']
```

## Advanced Usage

### Custom API URL

```python
client = DrimeClient(
    api_key="your_key",
    api_url="https://custom.api.url/v1",
)
```

### HTTP connection management

`DrimeClient` uses a lazily created `httpx.Client` with connection pooling, Bearer
authentication, configured timeouts, redirects, and application-level retry handling.
Call `client.close()` when you need to release its connection pool. A later request can
create a new client automatically.

```python
client = DrimeClient(api_key="your_key")

# Requests made by this client reuse its HTTP connection pool.
client.upload_file(Path("file1.txt"))
client.upload_file(Path("file2.txt"))

client.close()
```

## Validate Uploads

Before uploading, check for duplicates:

```python
# Validate files before upload
files = [
    {"name": "example.txt", "size": 1024, "relativePath": "docs/"},
    {"name": "image.jpg", "size": 51200, "relativePath": ""},
]
result = client.validate_uploads(files, workspace_id=0)
duplicates = result.get("duplicates", [])

if duplicates:
    print(f"Duplicate files found: {duplicates}")
```

Get an available name when there's a conflict:

```python
# Get available name for duplicate
new_name = client.get_available_name(
    "document.pdf", parent_id=12345, workspace_id=0
)
print(new_name)  # "document (1).pdf"
```

## Folder Operations

### Get Folder Count

```python
# Get number of items in a folder
count = client.get_folder_count(folder_id=481967773)
print(f"Folder contains {count} items")
```

### Get Folder Path

```python
# Get folder path hierarchy
result = client.get_folder_path("NDgxMDAzNjAzfA")
for folder in result["path"]:
    print(folder["name"])

# For vault folders
result = client.get_folder_path("MzQ0MzB8cGFkZA", vault_id=784)
```

### Get Folder by Name

```python
# Find folder by name
folder = client.get_folder_by_name("Documents")
print(f"Folder ID: {folder['id']}")

# Search in specific parent folder
folder = client.get_folder_by_name("Subfolder", parent_id=12345)

# Case-insensitive search
folder = client.get_folder_by_name("docs", case_sensitive=False)
```

### Resolve Identifiers

```python
# Resolve folder by ID or name
folder_id = client.resolve_folder_identifier("480432024")  # Returns 480432024
folder_id = client.resolve_folder_identifier("Documents")  # Looks up by name

# Resolve any entry (file or folder) by ID or name
entry_id = client.resolve_entry_identifier("test1.txt")
entry_id = client.resolve_entry_identifier("480432024")
```

## Notifications

```python
result = client.get_notifications(per_page=10, page=1)

for notification in result.get("pagination", {}).get("data", []):
    print(
        notification.get("type"),
        notification.get("created_at"),
        notification.get("data", {}),
    )
```

Notification `data` is type-specific. Treat it as an arbitrary payload rather than
assuming a fixed nested structure.

## Notes

```python
# Get all notes
notes = client.get_notes()
for note in notes:
    print(f"{note['title']}: {note['body']}")

# Get a single note by ID
result = client.get_note(note_id=1958, workspace_id=1593)
note = result["data"]
print(f"{note['title']}: {note['body']}")

# Update a note
result = client.update_note(
    note_id=1958,
    title="Updated Title",
    body="<p>Updated content</p>"
)
print(result["success"])  # True

# Update only the title
result = client.update_note_title(
    note_id=1958,
    title="New Title",
    token="your_token"
)
print(result["success"])  # True
```

## Space Usage

```python
usage = client.get_space_usage()
print(f"Used: {usage['used']}")
print(f"Available: {usage['available']}")
```

## Vault Operations

The vault provides encrypted file storage. Files are encrypted client-side before upload
and decrypted after download.

### Get Vault Information

```python
# Get vault metadata
result = client.get_vault()
vault = result["vault"]
print(f"Vault ID: {vault['id']}")
```

### List Vault Files

```python
# List vault root
result = client.get_vault_file_entries()
for entry in result.get("pagination", {}).get("data", []):
    print(entry["name"])

# List specific folder by hash
result = client.get_vault_file_entries(folder_hash="MzQ0MzB8cGFkZA")

# With pagination and sorting
result = client.get_vault_file_entries(
    page=1,
    per_page=50,
    order_by="name",
    order_dir="asc"
)
```

### Download Vault Files

```python
# Download encrypted file from vault
path = client.download_vault_file("MzQ0MzF8cGFkZA")
print(f"Downloaded to: {path}")

# Download to specific path
path = client.download_vault_file(
    "MzQ0MzF8cGFkZA",
    output_path=Path("/path/to/save/file.txt")
)
```

### Upload Vault Files

Vault uploads require client-side encryption:

```python
from pydrime.vault_crypto import unlock_vault, encrypt_file, encrypt_filename

# Get vault info and unlock
vault = client.get_vault()["vault"]
vault_key = unlock_vault(
    password="your_password",
    salt=vault["salt"],
    check=vault["check"],
    iv=vault["iv"]
)

# Encrypt file content and name
encrypted_content, content_iv = encrypt_file(vault_key, file_path)
encrypted_name, name_iv = encrypt_filename(vault_key, "secret.txt")

# Upload to vault
result = client.upload_vault_file(
    file_path=Path("secret.txt"),
    encrypted_content=encrypted_content,
    encrypted_name=encrypted_name,
    name_iv=name_iv,
    content_iv=content_iv,
    vault_id=vault["id"],
    parent_id=None  # Upload to root
)
```

### Delete Vault Files

```python
# Move vault file to trash
client.delete_vault_file_entries([123])

# Delete vault file permanently
client.delete_vault_file_entries([123], delete_forever=True)
```

### Create Vault Folder

```python
# Create folder in vault
result = client.create_vault_folder("MyFolder", vault_id=784)
folder_id = result["folder"]["id"]

# Create subfolder
result = client.create_vault_folder(
    "Subfolder",
    vault_id=784,
    parent_id=folder_id
)
```

## Type Hints

The API includes comprehensive type hints:

```python
from typing import Optional
from pathlib import Path
from pydrime import DrimeClient

def upload_files(client: DrimeClient, files: list[Path]) -> list[dict]:
    results = []
    for file_path in files:
        result = client.upload_file(file_path)
        results.append(result)
    return results
```
