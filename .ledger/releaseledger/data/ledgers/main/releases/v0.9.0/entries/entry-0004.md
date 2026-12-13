---
schema_version: 2
object_type: release_entry
versioning:
  schema_version: 1
  revision: 1
entry_id: entry-0004
release_version: v0.9.0
kind: changed
summary: Changed file-only commands to use the `pydrime file` group
status: accepted
audience: null
scopes: []
source_refs: []
paths: []
issues: []
prs: []
sources: []
contributors: []
breaking: true
internal: false
order: 4
---
Removed former flat root commands. The group includes `cat`, `head`, `tail`, `hash-check`, `verify-integrity`, `metadata`, `tags`, `backups`, `convert`, and `extract`.
