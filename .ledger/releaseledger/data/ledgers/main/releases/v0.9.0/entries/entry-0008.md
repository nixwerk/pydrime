---
schema_version: 2
object_type: release_entry
versioning:
  schema_version: 1
  revision: 1
entry_id: entry-0008
release_version: v0.9.0
kind: added
summary: Added `pydrime upload --verify-integrity` and reusable verified-upload services
status: accepted
audience: null
scopes: []
source_refs: []
paths: []
issues: []
prs: []
sources: []
contributors: []
breaking: false
internal: false
order: 8
---
Hash once, upload without declaring `fileHash`, and verify the exact returned entry ID. Mismatches and unverified outcomes remain distinct from upload errors.
