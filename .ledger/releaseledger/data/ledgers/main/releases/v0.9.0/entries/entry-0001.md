---
schema_version: 2
object_type: release_entry
versioning:
  schema_version: 1
  revision: 1
entry_id: entry-0001
release_version: v0.9.0
kind: fixed
summary: Fixed integrity verification failure exit codes and JSON result data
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
order: 1
---
`pydrime file verify-integrity` exits non-zero for a mismatch or unusable response and preserves semantic result data in JSON failures.
