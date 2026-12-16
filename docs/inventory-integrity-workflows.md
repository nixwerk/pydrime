# Integrity evidence, inventory, and typed workflows

PyDrime keeps integrity evidence separate from its local file inventory. The inventory
is a cache for browsing and reporting; it is not content verification, a sync manifest,
or authority for deletion. Typed workflow helpers combine the existing provider client,
profile policy, inventory, and evidence without adding a YAML workflow interpreter or
another synchronization engine.

## Exact-entry integrity evidence

`IntegrityEvidenceStore` persists a verification result for the exact tuple
`(account_id, workspace_id, entry_id)`. The backup-audit, cleanup, and verified-download
workflows derive the account ID from the authenticated Drime session. Lower-level store
and upload-service APIs require callers to pass that authenticated identifier and do not
infer identity. A record contains the expected local SHA-256, the validated server
SHA-256 when provided, the verification status and source, and the remote size and
update timestamp observed for that entry.

Evidence is trusted only when it has a validated `verified` status and matching expected
and server SHA-256 values. In normal PyDrime workflows, these values come from an
exact-entry Drime integrity response. A mismatch or unverified result may be retained
for reporting, but it is not trusted evidence. Consumers compare the stored namespace
and remote metadata with a fresh exact-entry response. A different account, workspace,
entry ID, size, or update timestamp makes the evidence stale and unusable. Staleness is
a trust invalidation: the old row may remain in SQLite, but it does not authorize a
restore or a new verification claim. Recording a later result for the same exact
namespace replaces the prior row.

The trust predicate is semantic and local. The database is permission-restricted, not a
signed or tamper-proof attestation; trust assumes the user's private filesystem
boundary.

The default database is `~/.local/share/pydrime/integrity-evidence.sqlite3`. Its
directory is private to the user and the database file is owner-readable and
owner-writable. Corrupt or unsupported evidence storage raises
`IntegrityEvidenceStoreError`; it is not treated as an empty evidence store. The
inventory database does not contain or replace integrity evidence.

`IntegrityService` interprets the server's exact-entry integrity response. A
provider-declared file hash field alone is not proof of verification. See {doc}`api` for
the low-level integrity semantics.

## Local SQLite inventory

`IndexStore` records remote metadata in a namespace keyed by authenticated account,
workspace, and selected root folder. The default database is
`$XDG_CACHE_HOME/pydrime/index.sqlite3`, or `~/.cache/pydrime/index.sqlite3` when
`XDG_CACHE_HOME` is unset. The default directory and database are private to the user. A
caller may select another database path explicitly.

A build or refresh stages entries in a generation-specific table while the CLI
recursively lists and paginates the selected remote scope. Only after the complete
traversal succeeds does one transaction publish that generation as current. Entries
absent from that complete generation are removed from the _local current cache_ in the
same transaction. An aborted or incomplete traversal leaves the previous published
generation unchanged and cannot imply that remote entries were deleted. Completed
generations are retained for offline comparison.

Corrupt, incomplete, or unsupported database state raises `IndexStoreError`. The CLI
does not convert it into an empty inventory. The cache's `remote_file_hash` field is
provider-declared metadata, and `opaque_download_id` is the provider's opaque download
identifier. Neither field is trusted content-verification evidence.

```bash
pydrime index build
pydrime index refresh
pydrime index search '*.pdf'
pydrime index status
pydrime index diff
pydrime index export --json
```

`index status` and `index search` read the local database without contacting Drime.
`index diff` compares the latest two complete generations, and export includes
`"authoritative": false`. Offline commands respect the active profile's workspace and
root namespace. If several cached accounts match an offline query, select one with
`--account-id` rather than guessing.

All inventory results are informational. A missing row, a diff, or an exported snapshot
never triggers a remote delete, restore, or sync action. The index is not a second
SyncEngine and must not be used as destructive-delete state.

## Typed workflow boundaries

These helpers are ordinary typed Python APIs. Workflow classes that accept an
`ExecutionContext` check profile policy before network access and return explicit
outcomes. The lower-level `VerifiedUploadService` has no policy context; callers using
it directly must authorize it. None interprets a declarative workflow file.

### Verified upload and share

`VerifiedUploadService` hashes a local file, uploads it without presenting the
client-calculated digest as trusted server evidence, then verifies the exact entry ID
returned by Drime. Batch outcomes distinguish upload failure, unavailable verification,
mismatch, and verified success; bounded workers preserve input ordering. A successful
upload is not deleted when verification or evidence storage fails. Evidence persistence
is optional and its result is reported separately.

`UploadVerifyShareWorkflow` requires read, write, and share permission. It shares only
the exact entry ID after successful integrity verification. A share failure leaves the
uploaded file in place, and an ambiguous share result is reported separately from a
confirmed failure.

### Backup audit

`BackupAuditWorkflow` accepts up to 100 unique exact entry IDs. It uses the
account-scoped inventory for local context, fetches fresh remote metadata, and
re-verifies only when trusted evidence still matches that exact entry. Each sample is
reported as `missing`, `unverified`, `mismatch`, or `verified`. It is read-only and does
not treat inventory presence as proof of backup integrity.

### Cleanup plan and apply

`CleanupPlanWorkflow` accepts up to 100 exact IDs from the latest complete inventory
generation. Planning performs reads only and produces a proposal tied to its account,
workspace, root, and scan ID. Before apply, the caller must explicitly supply the plan;
the workflow rechecks read and delete policy, namespace, latest generation, and each
entry's current metadata. Stale or changed plans do not mutate Drime. The only supported
action moves exact IDs to trash. Permanent deletion is not supported.

### Verified download and restore

`VerifiedDownloadWorkflow` requires current trusted evidence for the authenticated
account, workspace, and exact entry. It uses the fresh provider `hash` only as the
opaque download identifier, downloads into a temporary file beside the requested
destination, and calculates SHA-256 locally. It atomically replaces the destination only
when the digest matches the trusted expected value.

Missing or stale evidence prevents the download. A mismatch, unavailable verification,
or download failure leaves an existing destination unchanged. Failed partial or
mismatched temporary files are preserved and reported by default; callers can set
`preserve_failed_artifact=False` to request cleanup. The returned status and error code
do not include raw provider exception details.

This workflow does not change the SyncEngine adapter's conservative `content_hash=False`
behavior. Its opaque provider `download_id` remains distinct from the locally calculated
SHA-256 and from any provider-declared file hash.
